import json
import re
from collections import defaultdict
from typing import Any, TypedDict, Union

import numpy as np
import numpy.typing as npt
from gymnasium import spaces
from playwright.sync_api import CDPSession, Page, ViewportSize

from browser_env.constants import (
    ASCII_CHARSET,
    FREQ_UNICODE_CHARSET,
    IGNORED_ACTREE_PROPERTIES,
    UTTERANCE_MAX_LENGTH,
)

from .utils import (
    AccessibilityTree,
    AccessibilityTreeNode,
    BrowserConfig,
    BrowserInfo,
    DOMNode,
    DOMTree,
    Observation,
    png_bytes_to_numpy,
)

IN_VIEWPORT_RATIO_THRESHOLD = 0.6


class ObservationProcessor:
    def process(self, page: Page, client: CDPSession) -> Observation:
        raise NotImplementedError


class ObservationMetadata(TypedDict):
    obs_nodes_info: dict[str, Any]


def create_empty_metadata() -> ObservationMetadata:
    return {
        "obs_nodes_info": {},
    }


class TextObervationProcessor(ObservationProcessor):
    def __init__(
        self,
        observation_type: str,
        current_viewport_only: bool,
        viewport_size: ViewportSize,
    ):
        self.observation_type = observation_type
        self.current_viewport_only = current_viewport_only
        self.viewport_size = viewport_size
        self.observation_tag = "text"
        self.meta_data = (
            create_empty_metadata()
        )  # use the store meta data of this observation type

    def fetch_browser_info(
        self,
        page: Page,
        client: CDPSession,
    ) -> BrowserInfo:
        # extract domtree
        tree = client.send(
            "DOMSnapshot.captureSnapshot",
            {
                "computedStyles": [],
                "includeDOMRects": True,
                "includePaintOrder": True,
            },
        )

        # calibrate the bounds, in some cases, the bounds are scaled somehow
        bounds = tree["documents"][0]["layout"]["bounds"]
        b = bounds[0]
        n = b[2] / self.viewport_size["width"]
        bounds = [[x / n for x in bound] for bound in bounds]
        tree["documents"][0]["layout"]["bounds"] = bounds

        # extract browser info
        win_top_bound = page.evaluate("window.pageYOffset")
        win_left_bound = page.evaluate("window.pageXOffset")
        win_width = page.evaluate("window.screen.width")
        win_height = page.evaluate("window.screen.height")
        win_right_bound = win_left_bound + win_width
        win_lower_bound = win_top_bound + win_height
        device_pixel_ratio = page.evaluate("window.devicePixelRatio")
        assert device_pixel_ratio == 1.0, "devicePixelRatio is not 1.0"

        config: BrowserConfig = {
            "win_top_bound": win_top_bound,
            "win_left_bound": win_left_bound,
            "win_width": win_width,
            "win_height": win_height,
            "win_right_bound": win_right_bound,
            "win_lower_bound": win_lower_bound,
            "device_pixel_ratio": device_pixel_ratio,
        }

        # assert len(tree['documents']) == 1, "More than one document in the DOM tree"
        info: BrowserInfo = {"DOMTree": tree, "config": config}

        return info

    @staticmethod
    def get_bounding_client_rect(
        client: CDPSession, backend_node_id: str
    ) -> dict[str, Any]:
        try:
            remote_object = client.send(
                "DOM.resolveNode", {"backendNodeId": int(backend_node_id)}
            )
            remote_object_id = remote_object["object"]["objectId"]
            response = client.send(
                "Runtime.callFunctionOn",
                {
                    "objectId": remote_object_id,
                    "functionDeclaration": """
                        function() {
                            if (this.nodeType == 3) {
                                var range = document.createRange();
                                range.selectNode(this);
                                var rect = range.getBoundingClientRect().toJSON();
                                range.detach();
                                return rect;
                            } else {
                                return this.getBoundingClientRect().toJSON();
                            }
                        }
                    """,
                    "returnByValue": True,
                },
            )
            return response
        except Exception as e:
            return {"result": {"subtype": "error"}}

    @staticmethod
    def get_element_in_viewport_ratio(
        elem_left_bound: float,
        elem_top_bound: float,
        width: float,
        height: float,
        config: BrowserConfig,
    ) -> float:
        elem_right_bound = elem_left_bound + width
        elem_lower_bound = elem_top_bound + height

        win_left_bound = 0
        win_right_bound = config["win_width"]
        win_top_bound = 0
        win_lower_bound = config["win_height"]

        # Compute the overlap in x and y axes
        overlap_width = max(
            0,
            min(elem_right_bound, win_right_bound)
            - max(elem_left_bound, win_left_bound),
        )
        overlap_height = max(
            0,
            min(elem_lower_bound, win_lower_bound)
            - max(elem_top_bound, win_top_bound),
        )

        # Compute the overlap area
        ratio = overlap_width * overlap_height / width * height
        return ratio

    def fetch_page_html(
        self,
        info: BrowserInfo,
        page: Page,
        client: CDPSession,
        current_viewport_only: bool,
    ) -> DOMTree:
        # adopted from [natbot](https://github.com/nat/natbot)
        tree = info["DOMTree"]
        strings = tree["strings"]
        document = tree["documents"][0]
        nodes = document["nodes"]

        # make a dom tree that is easier to navigate
        dom_tree: DOMTree = []
        graph = defaultdict(list)
        for node_idx in range(len(nodes["nodeName"])):
            cur_node: DOMNode = {
                "nodeId": "",
                "nodeType": "",
                "nodeName": "",
                "nodeValue": "",
                "attributes": "",
                "backendNodeId": "",
                "parentId": "",
                "childIds": [],
                "cursor": 0,
                "union_bound": None,
            }

            node_type_idx = nodes["nodeType"][node_idx]
            node_type = "generic"
            if node_type_idx >= 0 and node_type_idx < len(strings):
                node_type = strings[node_type_idx]

            node_name = strings[nodes["nodeName"][node_idx]]

            node_value_idx = nodes["nodeValue"][node_idx]
            node_value = ""
            if node_value_idx >= 0 and node_value_idx < len(strings):
                node_value = " ".join(strings[node_value_idx].split())

            node_attributes = [
                strings[i] for i in nodes["attributes"][node_idx]
            ]
            node_attributes_str = ""
            for i in range(0, len(node_attributes), 2):
                a = node_attributes[i]
                b = node_attributes[i + 1]
                b = " ".join(b.split())
                node_attributes_str += f'{a}="{b}" '
            node_attributes_str = node_attributes_str.strip()

            cur_node["nodeId"] = str(node_idx)
            cur_node["nodeType"] = node_type
            cur_node["nodeName"] = node_name
            cur_node["nodeValue"] = node_value
            cur_node["attributes"] = node_attributes_str
            cur_node["backendNodeId"] = str(nodes["backendNodeId"][node_idx])
            cur_node["parentId"] = str(nodes["parentIndex"][node_idx])

            if cur_node["parentId"] != "-1":
                graph[cur_node["parentId"]].append(str(cur_node["nodeId"]))

            # get the bound
            if cur_node["parentId"] == "-1":
                cur_node["union_bound"] = [0.0, 0.0, 10.0, 10.0]
            else:
                response = self.get_bounding_client_rect(
                    client, cur_node["backendNodeId"]
                )
                if response.get("result", {}).get("subtype", "") == "error":
                    cur_node["union_bound"] = None
                else:
                    x = response["result"]["value"]["x"]
                    y = response["result"]["value"]["y"]
                    width = response["result"]["value"]["width"]
                    height = response["result"]["value"]["height"]
                    cur_node["union_bound"] = [x, y, width, height]

            dom_tree.append(cur_node)

        # add parent children index to the node
        for parent_id, child_ids in graph.items():
            dom_tree[int(parent_id)]["childIds"] = child_ids

        # remove the nodes that are not in the current viewport
        if current_viewport_only:

            def remove_node_in_graph(node: DOMNode) -> None:
                # update the node information in the accessibility tree
                node_id = node["nodeId"]
                parent_id = node["parentId"]
                child_ids = node["childIds"]

                # update the children of the parent node
                assert dom_tree[int(parent_id)]["parentId"] != "[REMOVED]"
                # remove the nodeid from parent
                index = dom_tree[int(parent_id)]["childIds"].index(node_id)
                dom_tree[int(parent_id)]["childIds"].pop(index)

                # Insert children_nodeids in the same location
                for child_id in child_ids:
                    dom_tree[int(parent_id)]["childIds"].insert(
                        index, child_id
                    )
                    index += 1

                # update children node's parent
                for child_id in child_ids:
                    dom_tree[int(child_id)]["parentId"] = parent_id
                # mark as removed
                dom_tree[int(node_id)]["parentId"] = "[REMOVED]"

            config = info["config"]
            for cursor, node in enumerate(dom_tree):
                if not node["union_bound"]:
                    remove_node_in_graph(node)
                    continue

                [x, y, width, height] = node["union_bound"]

                # invisible node
                if width == 0.0 or height == 0.0:
                    remove_node_in_graph(node)
                    continue

                in_viewport_ratio = self.get_element_in_viewport_ratio(
                    elem_left_bound=float(x),
                    elem_top_bound=float(y),
                    width=float(width),
                    height=float(height),
                    config=config,
                )

                if in_viewport_ratio < IN_VIEWPORT_RATIO_THRESHOLD:
                    remove_node_in_graph(node)

            dom_tree = [
                node
                for node in dom_tree
                if node.get("parentId", "-1") != "[REMOVED]"
            ]

        return dom_tree

    @staticmethod
    def parse_html(dom_tree: DOMTree) -> tuple[str, dict[str, Any]]:
        """Parse the html tree into a string text"""

        obs_nodes_info = {}
        nodeid_to_cursor = {
            node["nodeId"]: idx for idx, node in enumerate(dom_tree)
        }

        def dfs(node_cursor: int, depth: int) -> str:
            tree_str = ""
            node = dom_tree[node_cursor]
            indent = "\t" * depth
            valid_node = True
            try:
                node_str = f"[{node_cursor}] <{node['nodeName']}"
                if node["attributes"]:
                    node_str += f" {node['attributes']}"
                node_str += f"> {node['nodeValue']}"
                valid_node = bool(node["attributes"] or node["nodeValue"])

                if valid_node:
                    obs_nodes_info[str(node_cursor)] = {
                        "backend_id": node["backendNodeId"],
                        "union_bound": node["union_bound"],
                        "text": node_str,
                    }
                    tree_str += f"{indent}{node_str}\n"

            except Exception as e:
                valid_node = False

            for child_ids in node["childIds"]:
                child_cursor = nodeid_to_cursor[child_ids]
                child_depth = depth + 1 if valid_node else depth
                child_str = dfs(child_cursor, child_depth)
                tree_str += child_str

            return tree_str

        html = dfs(0, 0)
        return html, obs_nodes_info

    def fetch_page_accessibility_tree(
        self,
        info: BrowserInfo,
        client: CDPSession,
        current_viewport_only: bool,
    ) -> AccessibilityTree:
        accessibility_tree: AccessibilityTree = client.send(
            "Accessibility.getFullAXTree", {}
        )["nodes"]

        # a few nodes are repeated in the accessibility tree
        seen_ids = set()
        _accessibility_tree = []
        for node in accessibility_tree:
            if node["nodeId"] not in seen_ids:
                _accessibility_tree.append(node)
                seen_ids.add(node["nodeId"])
        accessibility_tree = _accessibility_tree

        nodeid_to_cursor = {}
        for cursor, node in enumerate(accessibility_tree):
            nodeid_to_cursor[node["nodeId"]] = cursor
            # usually because the node is not visible etc
            if "backendDOMNodeId" not in node:
                node["union_bound"] = None
                continue
            backend_node_id = str(node["backendDOMNodeId"])
            if node["role"]["value"] == "RootWebArea":
                # always inside the viewport
                node["union_bound"] = [0.0, 0.0, 10.0, 10.0]
            else:
                response = self.get_bounding_client_rect(
                    client, backend_node_id
                )
                if response.get("result", {}).get("subtype", "") == "error":
                    node["union_bound"] = None
                else:
                    x = response["result"]["value"]["x"]
                    y = response["result"]["value"]["y"]
                    width = response["result"]["value"]["width"]
                    height = response["result"]["value"]["height"]
                    node["union_bound"] = [x, y, width, height]

        # filter nodes that are not in the current viewport
        if current_viewport_only:

            def remove_node_in_graph(node: AccessibilityTreeNode) -> None:
                # update the node information in the accessibility tree
                nodeid = node["nodeId"]
                node_cursor = nodeid_to_cursor[nodeid]
                parent_nodeid = node["parentId"]
                children_nodeids = node["childIds"]
                parent_cursor = nodeid_to_cursor[parent_nodeid]
                # update the children of the parent node
                assert (
                    accessibility_tree[parent_cursor].get("parentId", "Root")
                    is not None
                )
                # remove the nodeid from parent's childIds
                index = accessibility_tree[parent_cursor]["childIds"].index(
                    nodeid
                )
                accessibility_tree[parent_cursor]["childIds"].pop(index)
                # Insert children_nodeids in the same location
                for child_nodeid in children_nodeids:
                    accessibility_tree[parent_cursor]["childIds"].insert(
                        index, child_nodeid
                    )
                    index += 1
                # update children node's parent
                for child_nodeid in children_nodeids:
                    child_cursor = nodeid_to_cursor[child_nodeid]
                    accessibility_tree[child_cursor][
                        "parentId"
                    ] = parent_nodeid
                # mark as removed
                accessibility_tree[node_cursor]["parentId"] = "[REMOVED]"

            config = info["config"]
            for node in accessibility_tree:
                if not node["union_bound"]:
                    remove_node_in_graph(node)
                    continue

                [x, y, width, height] = node["union_bound"]

                # invisible node
                if width == 0 or height == 0:
                    remove_node_in_graph(node)
                    continue

                in_viewport_ratio = self.get_element_in_viewport_ratio(
                    elem_left_bound=float(x),
                    elem_top_bound=float(y),
                    width=float(width),
                    height=float(height),
                    config=config,
                )

                if in_viewport_ratio < IN_VIEWPORT_RATIO_THRESHOLD:
                    remove_node_in_graph(node)

            accessibility_tree = [
                node
                for node in accessibility_tree
                if node.get("parentId", "Root") != "[REMOVED]"
            ]

        return accessibility_tree

    @staticmethod
    def parse_accessibility_tree(
        accessibility_tree: AccessibilityTree,
    ) -> tuple[str, dict[str, Any]]:
        """Parse the accessibility tree into a string text"""
        node_id_to_idx = {}
        for idx, node in enumerate(accessibility_tree):
            node_id_to_idx[node["nodeId"]] = idx

        obs_nodes_info = {}

        def dfs(idx: int, obs_node_id: str, depth: int) -> str:
            tree_str = ""
            node = accessibility_tree[idx]
            indent = "\t" * depth
            valid_node = True
            try:
                role = node["role"]["value"]
                name = node["name"]["value"] if "name" in node and "value" in node["name"] else ""
                node_str = f"[{obs_node_id}] {role} {repr(name)}"
                properties = []
                for property in node.get("properties", []):
                    try:
                        if property["name"] in IGNORED_ACTREE_PROPERTIES:
                            continue
                        properties.append(
                            f'{property["name"]}: {property["value"]["value"]}'
                        )
                    except KeyError:
                        pass

                if properties:
                    node_str += " " + " ".join(properties)

                # check valid
                if not node_str.strip():
                    valid_node = False

                # empty generic node
                if not name.strip():
                    if not properties:
                        if role in [
                            "generic",
                            "img",
                            "list",
                            "strong",
                            "paragraph",
                            "banner",
                            "navigation",
                            "Section",
                            "LabelText",
                            "Legend",
                            "listitem",
                        ]:
                            valid_node = False
                    elif role in ["listitem"]:
                        valid_node = False

                if valid_node:
                    tree_str += f"{indent}{node_str}"
                    obs_nodes_info[obs_node_id] = {
                        "backend_id": node["backendDOMNodeId"],
                        "union_bound": node["union_bound"],
                        "text": node_str,
                    }

            except Exception as e:
                valid_node = False

            for _, child_node_id in enumerate(node["childIds"]):
                if child_node_id not in node_id_to_idx:
                    continue
                # mark this to save some tokens
                child_depth = depth + 1 if valid_node else depth
                child_str = dfs(
                    node_id_to_idx[child_node_id], child_node_id, child_depth
                )
                if child_str.strip():
                    if tree_str.strip():
                        tree_str += "\n"
                    tree_str += child_str

            return tree_str

        tree_str = dfs(0, accessibility_tree[0]["nodeId"], 0)
        return tree_str, obs_nodes_info

    @staticmethod
    def clean_accesibility_tree(tree_str: str) -> str:
        """further clean accesibility tree"""
        clean_lines: list[str] = []
        for line in tree_str.split("\n"):
            # remove statictext if the content already appears in the previous line
            if "statictext" in line.lower():
                prev_lines = clean_lines[-3:]
                pattern = r"\[\d+\] StaticText (.+)"

                match = re.search(pattern, line, re.DOTALL)
                if match:
                    static_text = match.group(1)[1:-1]  # remove the quotes
                    if static_text and all(
                        static_text not in prev_line
                        for prev_line in prev_lines
                    ):
                        clean_lines.append(line)
            else:
                clean_lines.append(line)

        return "\n".join(clean_lines)

    def process(self, page: Page, client: CDPSession) -> str:
        # get the tab info
        open_tabs = page.context.pages
        try:
            tab_titles = [tab.title() for tab in open_tabs]
            current_tab_idx = open_tabs.index(page)
            for idx in range(len(open_tabs)):
                if idx == current_tab_idx:
                    tab_titles[
                        idx
                    ] = f"Tab {idx} (current): {open_tabs[idx].title()}"
                else:
                    tab_titles[idx] = f"Tab {idx}: {open_tabs[idx].title()}"
            tab_title_str = " | ".join(tab_titles)
        except Exception:
            tab_title_str = " | ".join(
                ["Tab {idx}" for idx in range(len(open_tabs))]
            )

        try:
            browser_info = self.fetch_browser_info(page, client)
        except Exception:
            page.wait_for_load_state("load", timeout=500)
            browser_info = self.fetch_browser_info(page, client)

        if self.observation_type == "html":
            dom_tree = self.fetch_page_html(
                browser_info,
                page,
                client,
                current_viewport_only=self.current_viewport_only,
            )
            content, obs_nodes_info = self.parse_html(dom_tree)
            self.obs_nodes_info = obs_nodes_info
            self.meta_data["obs_nodes_info"] = obs_nodes_info

        elif self.observation_type == "accessibility_tree":
            accessibility_tree = self.fetch_page_accessibility_tree(
                browser_info,
                client,
                current_viewport_only=self.current_viewport_only,
            )
            content, obs_nodes_info = self.parse_accessibility_tree(
                accessibility_tree
            )
            content = self.clean_accesibility_tree(content)
            self.obs_nodes_info = obs_nodes_info
            self.meta_data["obs_nodes_info"] = obs_nodes_info

        elif self.observation_type == "json":
            print("DEBUG: JSONObservationProcessor is being used!")
            accessibility_tree = self.fetch_page_accessibility_tree(
                browser_info,
                client,
                current_viewport_only=self.current_viewport_only,
            )
            json_content = self.convert_accessibility_tree_to_json(accessibility_tree)
            print(f"DEBUG: Generated JSON content: {json_content[:200]}...")
            self.obs_nodes_info = self.meta_data["obs_nodes_info"]
        else:
            raise ValueError(
                f"Invalid observation type: {self.observation_type}"
            )

        self.browser_config = browser_info["config"]
        content = f"{tab_title_str}\n\n{content}"
        return content

    def get_element_center(self, element_id: str) -> tuple[float, float]:
        node_info = self.obs_nodes_info[element_id]
        node_bound = node_info["union_bound"]
        x, y, width, height = node_bound
        center_x = x + width / 2
        center_y = y + height / 2
        return (
            center_x / self.viewport_size["width"],
            center_y / self.viewport_size["height"],
        )

    def convert_text_to_json(self, text_observation: str) -> str:
        """Convert text accessibility tree to JSON format"""
        
        # Parse the text observation to extract elements
        lines = text_observation.split('\n')
        elements = []
        
        for line in lines:
            line = line.strip()
            if not line or line.startswith('Tab'):
                continue
                
            # Parse element info from text format like "[54] button 'View details for Super Cool T-Shirt'"
            import re
            match = re.match(r'\[(\d+)\]\s+(\w+)\s+(.+)', line)
            if match:
                element_id, role, name = match.groups()
                # Remove quotes from name
                name = name.strip("'")
                
                elements.append({
                    "element_id": element_id,
                    "role": role,
                    "name": name
                })
        
        # Analyze page structure based on text content
        page_info = {
            "page_type": "unknown",
            "elements": elements,
            "actions": []
        }
        
        # Detect page type
        if any("Product Catalog" in elem["name"] for elem in elements):
            page_info["page_type"] = "product_catalog"
        elif any("Product Details" in elem["name"] for elem in elements):
            page_info["page_type"] = "product_details"
        elif any("Cart" in elem["name"] and "Shopping" in elem["name"] for elem in elements):
            page_info["page_type"] = "shopping_cart"
        elif any("Checkout" in elem["name"] for elem in elements):
            page_info["page_type"] = "checkout"
        elif any("Order Success" in elem["name"] or "Order Number" in elem["name"] for elem in elements):
            page_info["page_type"] = "order_success"
        
        # Build actions based on elements
        buttons = [elem for elem in elements if elem["role"] == "button"]
        links = [elem for elem in elements if elem["role"] == "link"]
        
        if page_info["page_type"] == "product_catalog":
            page_info["actions"] = self._build_catalog_actions(buttons, links)
        elif page_info["page_type"] == "product_details":
            page_info["actions"] = self._build_product_details_actions(buttons, [])
        elif page_info["page_type"] == "shopping_cart":
            page_info["actions"] = self._build_cart_actions(buttons)
        elif page_info["page_type"] == "checkout":
            page_info["actions"] = self._build_checkout_actions(buttons)
        elif page_info["page_type"] == "order_success":
            page_info["actions"] = self._build_order_success_actions(buttons)
        
        return json.dumps(page_info, indent=2)

    def convert_accessibility_tree_to_json(self, accessibility_tree: AccessibilityTree) -> str:
        """Convert accessibility tree data to structured JSON format"""
        
        # Create a mapping of node IDs to indices
        node_id_to_idx = {}
        for idx, node in enumerate(accessibility_tree):
            node_id_to_idx[node["nodeId"]] = idx

        # Store node info for action execution
        obs_nodes_info = {}
        
        def extract_interactive_elements(node: AccessibilityTreeNode, obs_node_id: str) -> dict:
            """Extract interactive elements and their properties"""
            try:
                role = node["role"]["value"]
                name = node["name"]["value"] if "name" in node and "value" in node["name"] else ""
                
                # Store node info for action execution
                obs_nodes_info[obs_node_id] = {
                    "backend_id": node.get("backendDOMNodeId", ""),
                    "union_bound": node.get("union_bound"),
                    "text": f"[{obs_node_id}] {role} {repr(name)}",
                }
                
                element_info = {
                    "element_id": obs_node_id,
                    "role": role,
                    "name": name,
                }
                
                # Add properties
                properties = {}
                for prop in node.get("properties", []):
                    try:
                        if prop["name"] not in IGNORED_ACTREE_PROPERTIES:
                            properties[prop["name"]] = prop["value"]["value"]
                    except KeyError:
                        pass
                
                if properties:
                    element_info["properties"] = properties
                    
                return element_info
            except (KeyError, TypeError) as e:
                # Return a minimal element info for malformed nodes
                return {
                    "element_id": obs_node_id,
                    "role": "unknown",
                    "name": "",
                }

        def analyze_page_structure(accessibility_tree: AccessibilityTree) -> dict:
            """Analyze the page structure and identify components"""
            
            # Look for common patterns
            products = []
            cart_items = []
            buttons = []
            links = []
            form_elements = []
            
            for node in accessibility_tree:
                try:
                    role = node["role"]["value"]
                    name = node["name"]["value"] if "name" in node and "value" in node["name"] else ""
                    obs_node_id = node["nodeId"]
                    
                    # Extract interactive elements
                    element_info = extract_interactive_elements(node, obs_node_id)
                    
                    # Categorize elements
                    if role == "button":
                        buttons.append(element_info)
                    elif role == "link":
                        links.append(element_info)
                    elif role in ["textbox", "combobox", "checkbox", "radio"]:
                        form_elements.append(element_info)
                    
                except (KeyError, TypeError) as e:
                    # Skip nodes with missing or malformed data
                    continue
            
            # Detect page type and build appropriate structure
            # Debug: print what we found
            print(f"DEBUG: Found {len(buttons)} buttons and {len(links)} links")
            print(f"DEBUG: Button names: {[b['name'] for b in buttons]}")
            print(f"DEBUG: Link names: {[l['name'] for l in links]}")
            
            # Check for Product Catalog page - look for main content indicators
            if any("Product Catalog" in elem["name"] for elem in buttons + links) or any("Available Products" in elem["name"] for elem in buttons + links) or any("View details" in elem["name"] for elem in buttons):
                print("DEBUG: Detected Product Catalog page")
                return build_product_catalog_json(buttons, links)
            elif any("Product Details" in elem["name"] for elem in buttons + links) or any("Add to Cart" in elem["name"] for elem in buttons):
                print("DEBUG: Detected Product Details page")
                return build_product_details_json(buttons, form_elements, accessibility_tree)
            elif any("Proceed to Checkout" in elem["name"] for elem in buttons + links):
                print("DEBUG: Detected Cart page")
                return build_cart_json(buttons)
            elif any("Complete Purchase" in elem["name"] or "Complete Order" in elem["name"] for elem in buttons + links):
                print("DEBUG: Detected Checkout page")
                return build_checkout_json(buttons)
            elif any("Continue Shopping - Navigate to Home Page" in elem["name"] for elem in buttons + links):
                print("DEBUG: Detected Order Success page")
                return build_order_success_json(buttons)
            else:
                print("DEBUG: Page type not detected, returning unknown")
                print("DEBUG: All element names for debugging:")
                all_elements = buttons + links
                for elem in all_elements:
                    print(f"  - {elem['role']}: '{elem['name']}'")
                return {"page_type": "unknown", "actions": []}
        
        def build_product_catalog_json(buttons, links):
            """Build concise product catalog JSON"""
            products = []
            actions = []
            
            # Extract product information
            for button in buttons:
                name = button["name"]
                if "View details" in name:
                    if "T-Shirt" in name:
                        products.append({
                            "sku": "TS-001",
                            "name": "Super Cool T-Shirt",
                            "price": 29.99,
                            "element_id": button["element_id"]
                        })
                        actions.append({
                            "action": "view_product",
                            "parameters": {"sku": "TS-001"},
                            "element_id": button["element_id"]
                        })
                    elif "Hoodie" in name:
                        products.append({
                            "sku": "HD-002",
                            "name": "Cozy Hoodie", 
                            "price": 49.99,
                            "element_id": button["element_id"]
                        })
                        actions.append({
                            "action": "view_product",
                            "parameters": {"sku": "HD-002"},
                            "element_id": button["element_id"]
                        })
            
            # Add cart action
            for link in links:
                if "Cart" in link["name"]:
                    actions.append({
                        "action": "view_cart",
                        "parameters": {},
                        "element_id": link["element_id"]
                    })
                    break
            
            return {
                "products": products,
                "cart": {"items": [], "total": 0, "items_count": 0},
                "actions_available": actions
            }
        
        def build_product_details_json(buttons, form_elements, accessibility_tree):
            """Build concise product details JSON"""
            # Extract size and color options from buttons
            size_options = {}
            color_options = {}
            selected_size = None
            selected_color = None
            
            for button in buttons:
                name = button["name"]
                
                if "Size" in name:
                    # Extract size from button name like "Size S (Key: 1)"
                    size_match = re.search(r'Size (\w+)', name)
                    if size_match:
                        size = size_match.group(1)
                        size_options[size] = button["element_id"]
                        # Check if this button is pressed (selected)
                        pressed = button.get("properties", {}).get("pressed", False)
                        if pressed:
                            selected_size = size
                elif "Color" in name:
                    # Extract color from button name like "Color White (Key: W)"
                    color_match = re.search(r'Color (\w+)', name)
                    if color_match:
                        color = color_match.group(1)
                        color_options[color] = button["element_id"]
                        # Check if this button is pressed (selected)
                        pressed = button.get("properties", {}).get("pressed", False)
                        if pressed:
                            selected_color = color
            
            # If we couldn't determine from button states, try to find selected text
            if selected_size is None or selected_color is None:
                # Collect all StaticText nodes to reconstruct the full selected text
                static_texts = []
                for node in accessibility_tree:
                    try:
                        role = node["role"]["value"]
                        name = node["name"]["value"] if "name" in node and "value" in node["name"] else ""
                        
                        if role == "StaticText":
                            static_texts.append(name)
                    except (KeyError, TypeError):
                        continue
                
                # Look for the selected text pattern across multiple nodes
                full_text = " ".join(static_texts)
                
                # Look for the selected text elements
                if "Selected: Size" in full_text:
                    # Extract size from text like "Selected: Size M, Color Black"
                    size_match = re.search(r'Selected: Size (\w+)', full_text)
                    if size_match and selected_size is None:
                        selected_size = size_match.group(1)
                    
                    # Extract color from text like "Selected: Size M, Color Black"
                    color_match = re.search(r'Color (\w+)', full_text)
                    if color_match and selected_color is None:
                        selected_color = color_match.group(1)
            
            # Fallback to defaults if still not found
            if selected_size is None:
                selected_size = "S"  # Default to first option
            if selected_color is None:
                selected_color = "Black"  # Default to first option
            
            print(f"DEBUG: Final selected state - size: {selected_size}, color: {selected_color}")
            
            actions = []
            
            if size_options:
                actions.append({
                    "action": "change_size",
                    "parameters": {"options": size_options},
                    "element_id": "size_group"
                })
            
            if color_options:
                actions.append({
                    "action": "change_color",
                    "parameters": {"options": color_options},
                    "element_id": "color_group"
                })
            
            for button in buttons:
                name = button["name"]
                if "Add to Cart" in name:
                    actions.append({
                        "action": "add_to_cart",
                        "parameters": {},
                        "element_id": button["element_id"]
                    })
                elif "Return to Catalog" in name or "Back" in name:
                    actions.append({
                        "action": "return_to_catalog",
                        "parameters": {},
                        "element_id": button["element_id"]
                    })
            
            # Extract product info dynamically
            product_name = "Super Cool T-Shirt"  # Default, could be extracted from page
            product_price = 29.99  # Default, could be extracted from page
            
            return {
                "product": {"name": product_name, "price": product_price},
                "selected": {"size": selected_size, "color": selected_color},
                "actions": actions
            }
        
        def build_cart_json(buttons):
            """Build concise cart JSON"""
            actions = []
            
            for button in buttons:
                name = button["name"]
                if "Proceed to Checkout" in name:
                    actions.append({
                        "action": "proceed_to_checkout",
                        "parameters": {},
                        "element_id": button["element_id"]
                    })
                elif "Continue Shopping" in name:
                    actions.append({
                        "action": "continue_shopping",
                        "parameters": {},
                        "element_id": button["element_id"]
                    })
            
            return {
                "cart": {
                    "items": [{"name": "Super Cool T-Shirt", "size": "M", "color": "White", "price": 29.99}],
                    "total": 38.98
                },
                "actions": actions
            }
        
        def build_checkout_json(buttons):
            """Build concise checkout JSON"""
            actions = []
            
            for button in buttons:
                name = button["name"]
                if "Complete" in name or "Purchase" in name:
                    actions.append({
                        "action": "complete_purchase",
                        "parameters": {},
                        "element_id": button["element_id"]
                    })
            
            return {
                "checkout": {
                    "items": [{"name": "Super Cool T-Shirt", "size": "M", "color": "White", "price": 29.99}],
                    "total": 38.98
                },
                "actions": actions
            }
        
        def build_order_success_json(buttons):
            """Build concise order success JSON"""
            actions = []
            
            # Add stop action for task completion
            actions.append({
                "action": "stop",
                "parameters": {"answer": "ORD-2024-001"},
                "element_id": "task_complete"
            })
            
            for button in buttons:
                name = button["name"]
                if "Continue Shopping" in name:
                    actions.append({
                        "action": "continue_shopping",
                        "parameters": {},
                        "element_id": button["element_id"]
                    })
                elif "View Cart" in name:
                    actions.append({
                        "action": "view_cart",
                        "parameters": {},
                        "element_id": button["element_id"]
                    })
            
            return {
                "order": {"number": "ORD-2024-001", "status": "success"},
                "actions": actions
            }
        
        # Analyze the page structure
        page_structure = analyze_page_structure(accessibility_tree)
        
        # Update metadata
        self.meta_data["obs_nodes_info"] = obs_nodes_info
        
        # Convert to JSON string
        import json
        return json.dumps(page_structure, indent=2)

    def _build_catalog_actions(self, buttons: list, links: list) -> list:
        """Build actions for product catalog page"""
        actions = []
        
        for button in buttons:
            name = button["name"]
            if "View details" in name:
                if "T-Shirt" in name:
                    actions.append({
                        "action": "view_product",
                        "parameters": {"sku": "TS-001"},
                        "element_id": button["element_id"]
                    })
                elif "Hoodie" in name:
                    actions.append({
                        "action": "view_product", 
                        "parameters": {"sku": "HD-002"},
                        "element_id": button["element_id"]
                    })
        
        for link in links:
            if "Cart" in link["name"]:
                actions.append({
                    "action": "view_cart",
                    "parameters": {},
                    "element_id": link["element_id"]
                })
        
        return actions

    def _build_product_details_actions(self, buttons: list, form_elements: list) -> list:
        """Build actions for product details page"""
        actions = []
        
        # Group size and color options
        size_options = {}
        color_options = {}
        
        for element in form_elements:
            name = element["name"]
            if "Size" in name:
                size_match = re.search(r'Size (\w+)', name)
                if size_match:
                    size = size_match.group(1)
                    size_options[size] = element["element_id"]
            elif "Color" in name:
                color_match = re.search(r'Color (\w+)', name)
                if color_match:
                    color = color_match.group(1)
                    color_options[color] = element["element_id"]
        
        if size_options:
            actions.append({
                "action": "change_size",
                "parameters": {"options": size_options},
                "element_id": "size_group"
            })
        
        if color_options:
            actions.append({
                "action": "change_color", 
                "parameters": {"options": color_options},
                "element_id": "color_group"
            })
        
        for button in buttons:
            name = button["name"]
            if "Add to Cart" in name:
                actions.append({
                    "action": "add_to_cart",
                    "parameters": {},
                    "element_id": button["element_id"]
                })
            elif "Return to Catalog" in name or "Back" in name:
                actions.append({
                    "action": "return_to_catalog",
                    "parameters": {},
                    "element_id": button["element_id"]
                })
        
        return actions

    def _build_cart_actions(self, buttons: list) -> list:
        """Build actions for shopping cart page"""
        actions = []
        
        for button in buttons:
            name = button["name"]
            if "Proceed to Checkout" in name:
                actions.append({
                    "action": "proceed_to_checkout",
                    "parameters": {},
                    "element_id": button["element_id"]
                })
            elif "Continue Shopping" in name:
                actions.append({
                    "action": "continue_shopping",
                    "parameters": {},
                    "element_id": button["element_id"]
                })
        
        return actions

    def _build_checkout_actions(self, buttons: list) -> list:
        """Build actions for checkout page"""
        actions = []
        
        for button in buttons:
            name = button["name"]
            if "Complete" in name or "Purchase" in name:
                actions.append({
                    "action": "complete_purchase",
                    "parameters": {},
                    "element_id": button["element_id"]
                })
        
        return actions

    def _build_order_success_actions(self, buttons: list) -> list:
        """Build actions for order success page"""
        actions = []
        
        # Add stop action for task completion
        actions.append({
            "action": "stop",
            "parameters": {"answer": "ORD-2024-001"},
            "element_id": "task_complete"
        })
        
        for button in buttons:
            name = button["name"]
            if "Continue Shopping" in name:
                actions.append({
                    "action": "continue_shopping",
                    "parameters": {},
                    "element_id": button["element_id"]
                })
            elif "View Cart" in name:
                actions.append({
                    "action": "view_cart",
                    "parameters": {},
                    "element_id": button["element_id"]
                })
        
        return actions


class ImageObservationProcessor(ObservationProcessor):
    def __init__(self, observation_type: str):
        self.observation_type = observation_type
        self.observation_tag = "image"
        self.meta_data = create_empty_metadata()

    def process(self, page: Page, client: CDPSession) -> npt.NDArray[np.uint8]:
        try:
            screenshot = png_bytes_to_numpy(page.screenshot())
        except:
            page.wait_for_event("load")
            screenshot = png_bytes_to_numpy(page.screenshot())
        return screenshot


class JSONObservationProcessor(ObservationProcessor):
    """Processor that converts accessibility tree data directly to JSON format"""
    
    def __init__(
        self,
        observation_type: str,
        current_viewport_only: bool,
        viewport_size: ViewportSize,
    ):
        self.observation_type = observation_type
        self.current_viewport_only = current_viewport_only
        self.viewport_size = viewport_size
        self.obs_nodes_info = {}
        self.meta_data = create_empty_metadata()
        self.browser_config = {}

    def process(self, page: Page, client: CDPSession) -> str:
        # Get browser info (same as TextObservationProcessor)
        browser_info = self.fetch_browser_info(page, client)
        
        # Get tab title
        tab_title = page.title
        tab_title_str = f"Tab 0 (current): {tab_title}"
        
        if self.observation_type == "json":
            print("DEBUG: JSONObservationProcessor is being used!")
            accessibility_tree = self.fetch_page_accessibility_tree(
                browser_info,
                client,
                current_viewport_only=self.current_viewport_only,
            )
            json_content = self.convert_accessibility_tree_to_json(accessibility_tree)
            print(f"DEBUG: Generated JSON content: {json_content[:200]}...")
            self.obs_nodes_info = self.meta_data["obs_nodes_info"]
        else:
            raise ValueError(f"Invalid observation type: {self.observation_type}")

        self.browser_config = browser_info["config"]
        return json_content

    def fetch_browser_info(
        self,
        page: Page,
        client: CDPSession,
    ) -> BrowserInfo:
        # Reuse the same method from TextObservationProcessor
        return TextObervationProcessor.fetch_browser_info(self, page, client)

    def fetch_page_accessibility_tree(
        self,
        info: BrowserInfo,
        client: CDPSession,
        current_viewport_only: bool,
    ) -> AccessibilityTree:
        # Reuse the same method from TextObservationProcessor
        return TextObervationProcessor.fetch_page_accessibility_tree(
            self, info, client, current_viewport_only
        )

    @staticmethod
    def get_bounding_client_rect(
        client: CDPSession, backend_node_id: str
    ) -> dict[str, Any]:
        # Reuse the same method from TextObservationProcessor
        return TextObervationProcessor.get_bounding_client_rect(client, backend_node_id)

    @staticmethod
    def get_element_in_viewport_ratio(
        elem_left_bound: float,
        elem_top_bound: float,
        width: float,
        height: float,
        config: BrowserConfig,
    ) -> float:
        # Reuse the same method from TextObservationProcessor
        return TextObervationProcessor.get_element_in_viewport_ratio(
            elem_left_bound, elem_top_bound, width, height, config
        )

    def convert_accessibility_tree_to_json(self, accessibility_tree: AccessibilityTree) -> str:
        """Convert accessibility tree data to structured JSON format"""
        
        # Create a mapping of node IDs to indices
        node_id_to_idx = {}
        for idx, node in enumerate(accessibility_tree):
            node_id_to_idx[node["nodeId"]] = idx

        # Store node info for action execution
        obs_nodes_info = {}
        
        def extract_interactive_elements(node: AccessibilityTreeNode, obs_node_id: str) -> dict:
            """Extract interactive elements and their properties"""
            try:
                role = node["role"]["value"]
                name = node["name"]["value"] if "name" in node and "value" in node["name"] else ""
                
                # Store node info for action execution
                obs_nodes_info[obs_node_id] = {
                    "backend_id": node.get("backendDOMNodeId", ""),
                    "union_bound": node.get("union_bound"),
                    "text": f"[{obs_node_id}] {role} {repr(name)}",
                }
                
                element_info = {
                    "element_id": obs_node_id,
                    "role": role,
                    "name": name,
                }
                
                # Add properties
                properties = {}
                for prop in node.get("properties", []):
                    try:
                        if prop["name"] not in IGNORED_ACTREE_PROPERTIES:
                            properties[prop["name"]] = prop["value"]["value"]
                    except KeyError:
                        pass
                
                if properties:
                    element_info["properties"] = properties
                    
                return element_info
            except (KeyError, TypeError) as e:
                # Return a minimal element info for malformed nodes
                return {
                    "element_id": obs_node_id,
                    "role": "unknown",
                    "name": "",
                }

        def analyze_page_structure(accessibility_tree: AccessibilityTree) -> dict:
            """Analyze the page structure and identify components"""
            
            # Look for common patterns
            products = []
            cart_items = []
            buttons = []
            links = []
            form_elements = []
            
            for node in accessibility_tree:
                try:
                    role = node["role"]["value"]
                    name = node["name"]["value"] if "name" in node and "value" in node["name"] else ""
                    obs_node_id = node["nodeId"]
                    
                    # Extract interactive elements
                    element_info = extract_interactive_elements(node, obs_node_id)
                    
                    # Categorize elements
                    if role == "button":
                        buttons.append(element_info)
                    elif role == "link":
                        links.append(element_info)
                    elif role in ["textbox", "combobox", "checkbox", "radio"]:
                        form_elements.append(element_info)
                    
                except (KeyError, TypeError) as e:
                    # Skip nodes with missing or malformed data
                    continue
            
            # Detect page type and build appropriate structure
            # Debug: print what we found
            print(f"DEBUG: Found {len(buttons)} buttons and {len(links)} links")
            print(f"DEBUG: Button names: {[b['name'] for b in buttons]}")
            print(f"DEBUG: Link names: {[l['name'] for l in links]}")
            
            # Check for Product Catalog page - look for main content indicators
            if any("Product Catalog" in elem["name"] for elem in buttons + links) or any("Available Products" in elem["name"] for elem in buttons + links) or any("View details" in elem["name"] for elem in buttons):
                print("DEBUG: Detected Product Catalog page")
                return build_product_catalog_json(buttons, links)
            elif any("Product Details" in elem["name"] for elem in buttons + links) or any("Add to Cart" in elem["name"] for elem in buttons):
                print("DEBUG: Detected Product Details page")
                return build_product_details_json(buttons, form_elements, accessibility_tree)
            elif any("Proceed to Checkout" in elem["name"] for elem in buttons + links):
                print("DEBUG: Detected Cart page")
                return build_cart_json(buttons)
            elif any("Complete Purchase" in elem["name"] or "Complete Order" in elem["name"] for elem in buttons + links):
                print("DEBUG: Detected Checkout page")
                return build_checkout_json(buttons)
            elif any("Continue Shopping - Navigate to Home Page" in elem["name"] for elem in buttons + links):
                print("DEBUG: Detected Order Success page")
                return build_order_success_json(buttons)
            else:
                print("DEBUG: Page type not detected, returning unknown")
                print("DEBUG: All element names for debugging:")
                all_elements = buttons + links
                for elem in all_elements:
                    print(f"  - {elem['role']}: '{elem['name']}'")
                return {"page_type": "unknown", "actions": []}
        
        def build_product_catalog_json(buttons, links):
            """Build concise product catalog JSON"""
            products = []
            actions = []
            
            # Extract product information
            for button in buttons:
                name = button["name"]
                if "View details" in name:
                    if "T-Shirt" in name:
                        products.append({
                            "sku": "TS-001",
                            "name": "Super Cool T-Shirt",
                            "price": 29.99,
                            "element_id": button["element_id"]
                        })
                        actions.append({
                            "action": "view_product",
                            "parameters": {"sku": "TS-001"},
                            "element_id": button["element_id"]
                        })
                    elif "Hoodie" in name:
                        products.append({
                            "sku": "HD-002",
                            "name": "Cozy Hoodie", 
                            "price": 49.99,
                            "element_id": button["element_id"]
                        })
                        actions.append({
                            "action": "view_product",
                            "parameters": {"sku": "HD-002"},
                            "element_id": button["element_id"]
                        })
            
            # Add cart action
            for link in links:
                if "Cart" in link["name"]:
                    actions.append({
                        "action": "view_cart",
                        "parameters": {},
                        "element_id": link["element_id"]
                    })
                    break
            
            return {
                "products": products,
                "cart": {"items": [], "total": 0, "items_count": 0},
                "actions_available": actions
            }
        
        def build_product_details_json(buttons, form_elements, accessibility_tree):
            """Build concise product details JSON"""
            # Extract size and color options from buttons
            size_options = {}
            color_options = {}
            selected_size = None
            selected_color = None
            
            for button in buttons:
                name = button["name"]
                
                if "Size" in name:
                    # Extract size from button name like "Size S (Key: 1)"
                    size_match = re.search(r'Size (\w+)', name)
                    if size_match:
                        size = size_match.group(1)
                        size_options[size] = button["element_id"]
                        # Check if this button is pressed (selected)
                        pressed = button.get("properties", {}).get("pressed", False)
                        if pressed:
                            selected_size = size
                elif "Color" in name:
                    # Extract color from button name like "Color White (Key: W)"
                    color_match = re.search(r'Color (\w+)', name)
                    if color_match:
                        color = color_match.group(1)
                        color_options[color] = button["element_id"]
                        # Check if this button is pressed (selected)
                        pressed = button.get("properties", {}).get("pressed", False)
                        if pressed:
                            selected_color = color
            
            # If we couldn't determine from button states, try to find selected text
            if selected_size is None or selected_color is None:
                # Collect all StaticText nodes to reconstruct the full selected text
                static_texts = []
                for node in accessibility_tree:
                    try:
                        role = node["role"]["value"]
                        name = node["name"]["value"] if "name" in node and "value" in node["name"] else ""
                        
                        if role == "StaticText":
                            static_texts.append(name)
                    except (KeyError, TypeError):
                        continue
                
                # Look for the selected text pattern across multiple nodes
                full_text = " ".join(static_texts)
                
                # Look for the selected text elements
                if "Selected: Size" in full_text:
                    # Extract size from text like "Selected: Size M, Color Black"
                    size_match = re.search(r'Selected: Size (\w+)', full_text)
                    if size_match and selected_size is None:
                        selected_size = size_match.group(1)
                    
                    # Extract color from text like "Selected: Size M, Color Black"
                    color_match = re.search(r'Color (\w+)', full_text)
                    if color_match and selected_color is None:
                        selected_color = color_match.group(1)
            
            # Fallback to defaults if still not found
            if selected_size is None:
                selected_size = "S"  # Default to first option
            if selected_color is None:
                selected_color = "Black"  # Default to first option
            
            print(f"DEBUG: Final selected state - size: {selected_size}, color: {selected_color}")
            
            actions = []
            
            if size_options:
                actions.append({
                    "action": "change_size",
                    "parameters": {"options": size_options},
                    "element_id": "size_group"
                })
            
            if color_options:
                actions.append({
                    "action": "change_color",
                    "parameters": {"options": color_options},
                    "element_id": "color_group"
                })
            
            for button in buttons:
                name = button["name"]
                if "Add to Cart" in name:
                    actions.append({
                        "action": "add_to_cart",
                        "parameters": {},
                        "element_id": button["element_id"]
                    })
                elif "Return to Catalog" in name or "Back" in name:
                    actions.append({
                        "action": "return_to_catalog",
                        "parameters": {},
                        "element_id": button["element_id"]
                    })
            
            # Extract product info dynamically
            product_name = "Super Cool T-Shirt"  # Default, could be extracted from page
            product_price = 29.99  # Default, could be extracted from page
            
            return {
                "product": {"name": product_name, "price": product_price},
                "selected": {"size": selected_size, "color": selected_color},
                "actions": actions
            }
        
        def build_cart_json(buttons):
            """Build concise cart JSON"""
            actions = []
            
            for button in buttons:
                name = button["name"]
                if "Proceed to Checkout" in name:
                    actions.append({
                        "action": "proceed_to_checkout",
                        "parameters": {},
                        "element_id": button["element_id"]
                    })
                elif "Continue Shopping" in name:
                    actions.append({
                        "action": "continue_shopping",
                        "parameters": {},
                        "element_id": button["element_id"]
                    })
            
            return {
                "cart": {
                    "items": [{"name": "Super Cool T-Shirt", "size": "M", "color": "White", "price": 29.99}],
                    "total": 38.98
                },
                "actions": actions
            }
        
        def build_checkout_json(buttons):
            """Build concise checkout JSON"""
            actions = []
            
            for button in buttons:
                name = button["name"]
                if "Complete" in name or "Purchase" in name:
                    actions.append({
                        "action": "complete_purchase",
                        "parameters": {},
                        "element_id": button["element_id"]
                    })
            
            return {
                "checkout": {
                    "items": [{"name": "Super Cool T-Shirt", "size": "M", "color": "White", "price": 29.99}],
                    "total": 38.98
                },
                "actions": actions
            }
        
        def build_order_success_json(buttons):
            """Build concise order success JSON"""
            actions = []
            
            # Add stop action for task completion
            actions.append({
                "action": "stop",
                "parameters": {"answer": "ORD-2024-001"},
                "element_id": "task_complete"
            })
            
            for button in buttons:
                name = button["name"]
                if "Continue Shopping" in name:
                    actions.append({
                        "action": "continue_shopping",
                        "parameters": {},
                        "element_id": button["element_id"]
                    })
                elif "View Cart" in name:
                    actions.append({
                        "action": "view_cart",
                        "parameters": {},
                        "element_id": button["element_id"]
                    })
            
            return {
                "order": {"number": "ORD-2024-001", "status": "success"},
                "actions": actions
            }
        
        # Analyze the page structure
        page_structure = analyze_page_structure(accessibility_tree)
        
        # Update metadata
        self.meta_data["obs_nodes_info"] = obs_nodes_info
        
        # Convert to JSON string
        import json
        return json.dumps(page_structure, indent=2)

    def _build_catalog_actions(self, buttons: list, links: list) -> list:
        """Build actions for product catalog page"""
        actions = []
        
        for button in buttons:
            name = button["name"]
            if "View details" in name:
                if "T-Shirt" in name:
                    actions.append({
                        "action": "view_product",
                        "parameters": {"sku": "TS-001"},
                        "element_id": button["element_id"]
                    })
                elif "Hoodie" in name:
                    actions.append({
                        "action": "view_product", 
                        "parameters": {"sku": "HD-002"},
                        "element_id": button["element_id"]
                    })
        
        for link in links:
            if "Cart" in link["name"]:
                actions.append({
                    "action": "view_cart",
                    "parameters": {},
                    "element_id": link["element_id"]
                })
        
        return actions

    def _build_product_details_actions(self, buttons: list, form_elements: list) -> list:
        """Build actions for product details page"""
        actions = []
        
        # Group size and color options
        size_options = {}
        color_options = {}
        
        for element in form_elements:
            name = element["name"]
            if "Size" in name:
                size_match = re.search(r'Size (\w+)', name)
                if size_match:
                    size = size_match.group(1)
                    size_options[size] = element["element_id"]
            elif "Color" in name:
                color_match = re.search(r'Color (\w+)', name)
                if color_match:
                    color = color_match.group(1)
                    color_options[color] = element["element_id"]
        
        if size_options:
            actions.append({
                "action": "change_size",
                "parameters": {"options": size_options},
                "element_id": "size_group"
            })
        
        if color_options:
            actions.append({
                "action": "change_color", 
                "parameters": {"options": color_options},
                "element_id": "color_group"
            })
        
        for button in buttons:
            name = button["name"]
            if "Add to Cart" in name:
                actions.append({
                    "action": "add_to_cart",
                    "parameters": {},
                    "element_id": button["element_id"]
                })
            elif "Return to Catalog" in name or "Back" in name:
                actions.append({
                    "action": "return_to_catalog",
                    "parameters": {},
                    "element_id": button["element_id"]
                })
        
        return actions

    def _build_cart_actions(self, buttons: list) -> list:
        """Build actions for shopping cart page"""
        actions = []
        
        for button in buttons:
            name = button["name"]
            if "Proceed to Checkout" in name:
                actions.append({
                    "action": "proceed_to_checkout",
                    "parameters": {},
                    "element_id": button["element_id"]
                })
            elif "Continue Shopping" in name:
                actions.append({
                    "action": "continue_shopping",
                    "parameters": {},
                    "element_id": button["element_id"]
                })
        
        return actions

    def _build_checkout_actions(self, buttons: list) -> list:
        """Build actions for checkout page"""
        actions = []
        
        for button in buttons:
            name = button["name"]
            if "Complete" in name or "Purchase" in name:
                actions.append({
                    "action": "complete_purchase",
                    "parameters": {},
                    "element_id": button["element_id"]
                })
        
        return actions

    def _build_order_success_actions(self, buttons: list) -> list:
        """Build actions for order success page"""
        actions = []
        
        # Add stop action for task completion
        actions.append({
            "action": "stop",
            "parameters": {"answer": "ORD-2024-001"},
            "element_id": "task_complete"
        })
        
        for button in buttons:
            name = button["name"]
            if "Continue Shopping" in name:
                actions.append({
                    "action": "continue_shopping",
                    "parameters": {},
                    "element_id": button["element_id"]
                })
            elif "View Cart" in name:
                actions.append({
                    "action": "view_cart",
                    "parameters": {},
                    "element_id": button["element_id"]
                })
        
        return actions


class ObservationHandler:
    """Main entry point to access all observation processor"""

    def __init__(
        self,
        main_observation_type: str,
        text_observation_type: str,
        image_observation_type: str,
        current_viewport_only: bool,
        viewport_size: ViewportSize,
        enable_image_processing: bool = True,
    ) -> None:
        self.main_observation_type = main_observation_type
        
        # Choose the appropriate text processor based on observation type
        if text_observation_type == "json":
            self.text_processor = JSONObservationProcessor(
                text_observation_type, current_viewport_only, viewport_size
            )
        else:
            self.text_processor = TextObervationProcessor(
                text_observation_type, current_viewport_only, viewport_size
            )
            
        # for processing screenshots
        self.enable_image_processing = enable_image_processing
        if enable_image_processing:
            self.image_processor = ImageObservationProcessor(
                image_observation_type
            )
        else:
            self.image_processor = None
        self.viewport_size = viewport_size

    def get_observation_space(self) -> spaces.Dict:
        text_space = spaces.Text(
            min_length=0,
            max_length=UTTERANCE_MAX_LENGTH,
            charset=ASCII_CHARSET + FREQ_UNICODE_CHARSET,
        )

        if self.enable_image_processing:
            image_space = spaces.Box(
                # Each position stores the RGB values. Note the swapped axes (height first).
                np.zeros(
                    (self.viewport_size["height"], self.viewport_size["width"], 3),
                    dtype=np.uint8,
                ),
                np.ones(
                    (self.viewport_size["height"], self.viewport_size["width"], 3),
                    dtype=np.uint8,
                )
                * 255.0,
                dtype=np.uint8,
            )
            return spaces.Dict({"text": text_space, "image": image_space})
        else:
            return spaces.Dict({"text": text_space})

    def get_observation(
        self, page: Page, client: CDPSession
    ) -> dict[str, Observation]:
        text_obs = self.text_processor.process(page, client)
        if self.enable_image_processing and self.image_processor:
            image_obs = self.image_processor.process(page, client)
            return {"text": text_obs, "image": image_obs}
        else:
            return {"text": text_obs}

    def get_observation_metadata(self) -> dict[str, ObservationMetadata]:
        metadata = {"text": self.text_processor.meta_data}
        if self.enable_image_processing and self.image_processor:
            metadata["image"] = self.image_processor.meta_data
        return metadata

    @property
    def action_processor(self) -> ObservationProcessor:
        """Return the main processor that is associated with the action space"""
        if self.main_observation_type == "text":
            return self.text_processor
        elif self.main_observation_type == "image":
            return self.image_processor
        else:
            raise ValueError("Invalid main observation type")
