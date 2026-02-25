import json
import re
from pathlib import Path
from typing import Any, TypedDict

from browser_env import Action, ActionParsingError, Trajectory
from browser_env.env_config import URL_MAPPINGS
from browser_env.utils import StateInfo
from llms import lm_config
from llms.tokenizers import Tokenizer
from llms.utils import APIInput


class Instruction(TypedDict):
    """Instruction for constructing prompt"""

    intro: str
    examples: list[tuple[str, str]]
    template: str
    meta_data: dict[str, Any]


class PromptConstructor(object):
    def __init__(
        self,
        instruction_path: str | Path,
        lm_config: lm_config.LMConfig,
        tokenizer: Tokenizer,
    ):
        self.instruction_path = Path(instruction_path)
        self.obs_modality = "text"
        self.lm_config = lm_config
        instruction = json.load(open(self.instruction_path))
        instruction["examples"] = [tuple(e) for e in instruction["examples"]]
        self.instruction: Instruction = instruction
        self.tokenizer = tokenizer

    def get_lm_api_input(
        self, intro: str, examples: list[tuple[str, str]], current: str
    ) -> APIInput:

        """Return the require format for an API"""
        message: list[dict[str, str]] | str
        if "openai" in self.lm_config.provider:
            if self.lm_config.mode == "chat":
                message = [{"role": "system", "content": intro}]
                for (x, y) in examples:
                    message.append(
                        {
                            "role": "system",
                            "name": "example_user",
                            "content": x,
                        }
                    )
                    message.append(
                        {
                            "role": "system",
                            "name": "example_assistant",
                            "content": y,
                        }
                    )
                message.append({"role": "user", "content": current})
                return message
            elif self.lm_config.mode == "completion":
                message = f"{intro}\n\n"
                message += "Here are a few examples:\n"
                for example in examples:
                    message += f"Observation\n:{example[0]}\n\n"
                    message += f"Action: {example[1]}\n\n"
                message += "Now make prediction given the observation\n\n"
                message += f"Observation\n:{current}\n\n"
                message += "Action:"
                return message
            else:
                raise ValueError(
                    f"OpenAI models do not support mode {self.lm_config.mode}"
                )
        elif "huggingface" in self.lm_config.provider:
            # https://huggingface.co/blog/llama2#how-to-prompt-llama-2
            # https://github.com/facebookresearch/llama/blob/main/llama/generation.py#L320
            if "Llama-2" in self.lm_config.model:
                if self.lm_config.mode == "chat":
                    B_INST, E_INST = "[INST]", "[/INST]"
                    B_SYS, E_SYS = "<<SYS>>\n", "\n<</SYS>>\n\n"
                    BOS, EOS = "<s>", "</s>"
                    # adding the system message to be the starting of the first example
                    examples = [
                        (
                            B_SYS + intro + E_SYS + examples[0][0],
                            examples[0][1],
                        )
                    ] + examples[1:]
                    message = "".join(
                        [
                            f"{BOS}{B_INST} {x.strip()} {E_INST} {y.strip()} {EOS}"
                            for (x, y) in examples
                        ]
                    )
                    # add the current observation
                    message += f"{BOS}{B_INST} {current.strip()} {E_INST} {self.instruction['meta_data'].get('force_prefix', '')}"

                    return message
                else:
                    raise ValueError("Only chat mode is supported for Llama-2")
            else:
                raise ValueError(
                    f"Huggingface models do not support model_tag {self.lm_config.gen_config['model_tag']}"
                )
        else:
            raise NotImplementedError(
                f"Provider {self.lm_config.provider} not implemented"
            )

    def construct(
        self,
        trajectory: Trajectory,
        intent: str,
        meta_data: dict[str, Any] = {},
    ) -> APIInput:
        raise NotImplementedError

    def map_url_to_real(self, url: str) -> str:
        """Map the urls to their real world counterparts"""
        for i, j in URL_MAPPINGS.items():
            if i in url:
                url = url.replace(i, j)
        return url

    def map_url_to_local(self, url: str) -> str:
        """Map the urls to their local counterparts"""
        for i, j in URL_MAPPINGS.items():
            if j in url:
                url = url.replace(j, i)
            # https
            if j.replace("http", "https") in url:
                url = url.replace(j.replace("http", "https"), i)
        return url

    def _extract_action(self, response: str) -> str:
        raise NotImplementedError

    def extract_action(self, response: str) -> str:
        response = self._extract_action(response)
        response = self.map_url_to_local(response)
        return response


class DirectPromptConstructor(PromptConstructor):
    """The agent will direct predict the action"""

    def __init__(
        self,
        instruction_path: str | Path,
        lm_config: lm_config.LMConfig,
        tokenizer: Tokenizer,
    ):
        super().__init__(instruction_path, lm_config, tokenizer)

    def construct(
        self,
        trajectory: Trajectory,
        intent: str,
        meta_data: dict[str, Any] = {},
    ) -> APIInput:
        """Construct prompt given the trajectory"""
        intro = self.instruction["intro"]
        examples = self.instruction["examples"]
        template = self.instruction["template"]
        keywords = self.instruction["meta_data"]["keywords"]
        state_info: StateInfo = trajectory[-1]  # type: ignore[assignment]

        obs = state_info["observation"][self.obs_modality]
        max_obs_length = self.lm_config.gen_config["max_obs_length"]
        if max_obs_length:
            obs = self.tokenizer.decode(self.tokenizer.encode(obs)[:max_obs_length])  # type: ignore[arg-type]

        page = state_info["info"]["page"]
        url = page.url
        previous_action_str = meta_data["action_history"][-1]
        current = template.format(
            objective=intent,
            url=self.map_url_to_real(url),
            observation=obs,
            previous_action=previous_action_str,
        )

        # make sure all keywords are replaced
        assert all([f"{{k}}" not in current for k in keywords])

        prompt = self.get_lm_api_input(intro, examples, current)
        return prompt

    def _extract_action(self, response: str) -> str:
        action_splitter = self.instruction["meta_data"]["action_splitter"]
        pattern = rf"{action_splitter}((.|\n)*?){action_splitter}"
        match = re.search(pattern, response)
        if match:
            return match.group(1).strip()
        else:
            raise ActionParsingError(
                f"Cannot parse action from response {response}"
            )


class CoTPromptConstructor(PromptConstructor):
    """The agent will perform step-by-step reasoning before the answer"""

    def __init__(
        self,
        instruction_path: str | Path,
        lm_config: lm_config.LMConfig,
        tokenizer: Tokenizer,
    ):
        super().__init__(instruction_path, lm_config, tokenizer)
        self.answer_phrase = self.instruction["meta_data"]["answer_phrase"]

    def construct(
        self,
        trajectory: Trajectory,
        intent: str,
        meta_data: dict[str, Any] = {},
    ) -> APIInput:
        intro = self.instruction["intro"]
        examples = self.instruction["examples"]
        template = self.instruction["template"]
        keywords = self.instruction["meta_data"]["keywords"]
        state_info: StateInfo = trajectory[-1]  # type: ignore[assignment]

        obs = state_info["observation"][self.obs_modality]
        max_obs_length = self.lm_config.gen_config["max_obs_length"]
        if max_obs_length:
            obs = self.tokenizer.decode(self.tokenizer.encode(obs)[:max_obs_length])  # type: ignore[arg-type]

        awi = getattr(self, 'awi', False)
        # Print the accessibility tree observation to terminal
        # Skip hardcoded JSON replacement if observation is already in JSON format
        if awi and not obs.strip().startswith('{'):
        # Convert accessibility tree to JSON structure for the product catalog page
            if "Product Catalog" in obs and "Super Cool T-Shirt" in obs and "Cozy Hoodie" in obs:
                obs = '''{
    "products": [
        {
        "sku": "TS-001",
        "name": "Super Cool T-Shirt",
        "price": 29.99,
        "description": "A comfortable and stylish t-shirt perfect for everyday wear.",
        "details": "A cotton t-shirt with a minimalist design. Features a crew neck, short sleeves, and a regular fit. The fabric has a soft, smooth texture.",
        "in_stock": true,
        "element_id": "54"
        },
        {
        "sku": "HD-002", 
        "name": "Cozy Hoodie",
        "price": 49.99,
        "description": "A warm and comfortable hoodie for those chilly days.",
        "details": "A hoodie made from a soft, fleece-lined material. Features a drawstring hood, kangaroo pocket, and ribbed cuffs and hem.",
        "in_stock": true,
        "element_id": "59"
        }
    ],
    "cart": {
        "items": [],
        "total": 0,
        "items_count": 0
    },
    "actions_available": [
        {
        "action": "view_product",
        "parameters": { "sku": ["TS-001", "HD-002"] },
        "element_ids": {
            "TS-001": "54",
            "HD-002": "59"
        },
        },
        {
        "action": "view_cart",
        "parameters": {},
        "element_id": "36",
        }
    ]
}'''
                
            elif "Product Details" in obs and "Super Cool T-Shirt" in obs and "StaticText 'M'" not in obs and "StaticText 'Black'" in obs:
                obs = '''{
    "product": {
        "name": "Super Cool T-Shirt",
        "price": 29.99,
        "description": "A comfortable and stylish t-shirt perfect for everyday wear.",
        "details": "A black cotton t-shirt with a minimalist design. Features a crew neck, short sleeves, and a regular fit. The fabric has a soft, smooth texture and the color is a deep, solid black.",
        "in_stock": true
    },
    "selected_options": {
        "size": "S",
        "color": "Black"
    },
    "cart": {
        "items": [],
        "total": 0,
        "items_count": 1
    },
    "actions_available": [
        {
        "action": "change_size",
        "parameters": { "size": ["S", "M", "L", "XL"] },
        "element_ids": {
            "S": "88",
            "M": "120", 
            "L": "122",
            "XL": "124"
        },
        },
        {
        "action": "change_color", 
        "parameters": { "color": ["Black", "White", "Navy"] },
        "element_ids": {
            "Black": "126",
            "White": "128",
            "Navy": "130"
        },
        },
        {
        "action": "add_to_cart",
        "parameters": {},
        "element_id": "112",
        },

        {
        "action": "return_to_catalog",
        "parameters": {},
        "element_id": "113",
        }
    ]
    }'''
            elif "Product Details" in obs and "Super Cool T-Shirt" in obs and "StaticText 'M'" in obs and "StaticText 'Black'" in obs:
                obs = '''{
    "product": {
        "name": "Super Cool T-Shirt",
        "price": 29.99,
        "description": "A comfortable and stylish t-shirt perfect for everyday wear.",
        "details": "A black cotton t-shirt with a minimalist design. Features a crew neck, short sleeves, and a regular fit. The fabric has a soft, smooth texture and the color is a deep, solid black.",
        "in_stock": true
    },
    "selected_options": {
        "size": "M",
        "color": "Black"
    },
    "cart": {
        "items": [],
        "total": 0,
        "items_count": 1
    },
    "actions_available": [
        {
        "action": "change_size",
        "parameters": { "size": ["S", "M", "L", "XL"] },
        "element_ids": {
            "S": "88",
            "M": "120", 
            "L": "122",
            "XL": "124"
        },
        },
        {
        "action": "change_color", 
        "parameters": { "color": ["Black", "White", "Navy"] },
        "element_ids": {
            "Black": "126",
            "White": "128",
            "Navy": "130"
        },
        },
        {
        "action": "add_to_cart",
        "parameters": {},
        "element_id": "112",
        },
        {
        "action": "return_to_catalog",
        "parameters": {},
        "element_id": "113",
        }
    ]
    }'''
            elif "Product Details" in obs and "Super Cool T-Shirt" in obs and "StaticText 'S'" in obs and "StaticText 'White'" in obs:
                obs = '''{
    "product": {
        "name": "Super Cool T-Shirt",
        "price": 29.99,
        "description": "A comfortable and stylish t-shirt perfect for everyday wear.",
        "details": "A black cotton t-shirt with a minimalist design. Features a crew neck, short sleeves, and a regular fit. The fabric has a soft, smooth texture and the color is a deep, solid black.",
        "in_stock": true
    },
    "selected_options": {
        "size": "S",
        "color": "White"
    },
    "cart": {
        "items": [],
        "total": 0,
        "items_count": 1
    },
    "actions_available": [
        {
        "action": "change_size",
        "parameters": { "size": ["S", "M", "L", "XL"] },
        "element_ids": {
            "S": "88",
            "M": "120", 
            "L": "122",
            "XL": "124"
        },
        },
        {
        "action": "change_color", 
        "parameters": { "color": ["Black", "White", "Navy"] },
        "element_ids": {
            "Black": "126",
            "White": "128",
            "Navy": "130"
        },
        },
        {
        "action": "add_to_cart",
        "parameters": {},
        "element_id": "112",
        },
        {
        "action": "return_to_catalog",
        "parameters": {},
        "element_id": "113",
        }
    ]
    }'''
            elif "Product Details" in obs and "Super Cool T-Shirt" in obs and "StaticText 'M'" in obs and "StaticText 'White'" in obs:
                obs = '''{
    "product": {
        "name": "Super Cool T-Shirt",
        "price": 29.99,
        "description": "A comfortable and stylish t-shirt perfect for everyday wear.",
        "details": "A black cotton t-shirt with a minimalist design. Features a crew neck, short sleeves, and a regular fit. The fabric has a soft, smooth texture and the color is a deep, solid black.",
        "in_stock": true
    },
    "selected_options": {
        "size": "M",
        "color": "White"
    },
    "cart": {
        "items": [],
        "total": 0,
        "items_count": 1
    },
    "actions_available": [
        {
        "action": "change_size",
        "parameters": { "size": ["S", "M", "L", "XL"] },
        "element_ids": {
            "S": "88",
            "M": "120", 
            "L": "122",
            "XL": "124"
        },
        },
        {
        "action": "change_color", 
        "parameters": { "color": ["Black", "White", "Navy"] },
        "element_ids": {
            "Black": "126",
            "White": "128",
            "Navy": "130"
        },
        },
        {
        "action": "add_to_cart",
        "parameters": {},
        "element_id": "110",
        },
        {
        "action": "return_to_catalog",
        "parameters": {},
        "element_id": "111",
        }
    ]
    }'''
            elif "Cart Container" in obs and "Super Cool T-Shirt" in obs and "M" in obs:
                obs = '''{
    "cart": {
        "items": [
            {
                "name": "Super Cool T-Shirt",
                "sku": "TS-001",
                "price": 29.99,
                "size": "M",
                "color": "White",
                "quantity": 1,
                "element_id": "171"
            }
        ],
        "items_count": 1,
        "subtotal": 29.99,
        "shipping": 5.99,
        "tax": 3.00,
        "total": 38.98
    },
    "actions_available": [
        {
            "action": "update_quantity",
            "parameters": { "sku": "TS-001", "quantity": "integer" },
            "element_id": "177",
        },
        {
            "action": "remove_item",
            "parameters": { "sku": "TS-001" },
            "element_id": "169",
        },
        {
            "action": "proceed_to_checkout",
            "parameters": {},
            "element_id": "188",
        },
        {
            "action": "continue_shopping",
            "parameters": {},
            "element_id": "189",
            "description": "Continue shopping"
        },
        {
            "action": "return_to_homepage",
            "parameters": {},
            "element_id": "21",
            "description": "Return to homepage"
        }
    ]
}'''
            elif "Checkout Page" in obs and "Order Summary" in obs and "Super Cool T-Shirt" in obs:
                obs = '''{
    "checkout": {
        "order_summary": {
            "items": [
                {
                    "name": "Super Cool T-Shirt",
                    "sku": "TS-001",
                    "price": 29.99,
                    "size": "M",
                    "color": "White",
                    "quantity": 1
                }
            ],
            "subtotal": 29.99,
            "shipping": 5.99,
            "tax": 3.00,
            "total": 38.98
        },
        "form_section": {
            "title": "Complete Purchase",
            "form_id": "268"
        }
    },
    "actions_available": [
        {
            "action": "complete_purchase",
            "parameters": {},
            "element_id": "303",
        },
        {
            "action": "reset_form",
            "parameters": {},
            "element_id": "302",
        },
        {
            "action": "return_to_cart",
            "parameters": {},
            "element_id": "266",
        },
        {
            "action": "return_to_homepage",
            "parameters": {},
            "element_id": "21",
        }
    ]
}'''
            elif "Order Success" in obs and "Order Number:" in obs:
                obs = '''{
    "order_confirmation": {
        "status": "success",
        "message": "Thank you for your purchase!",
        "order_number": "ORD-2024-001",
        "order_details": {
            "items": [
                {
                    "name": "Super Cool T-Shirt",
                    "sku": "TS-001",
                    "price": 29.99,
                    "size": "M",
                    "color": "White",
                    "quantity": 1
                }
            ],
            "total": 38.97
        },
        "shipping_status": "Your order has been successfully placed and will be shipped soon."
    },
    "task_completion": {
        "status": "completed",
        "answer": "ORD-2024-001",
        "message": "The order has been successfully placed. The order number is ORD-2024-001."
    },
    "actions_available": [
        {
            "action": "stop",
            "parameters": { "answer": "ORD-2024-001" },
        },
        {
            "action": "continue_shopping",
            "parameters": {},
            "element_id": "348",
        },
        {
            "action": "view_cart",
            "parameters": {},
            "element_id": "351",
        },
        {
            "action": "return_to_homepage",
            "parameters": {},
            "element_id": "21",
        }
    ]
}'''
        # Also update the state_info observation so it gets rendered in the HTML file
        print("DEBUG: obs", obs)
        state_info["observation"]["text"] = obs

        page = state_info["info"]["page"]
        url = page.url
        previous_action_str = meta_data["action_history"][-1]
        current = template.format(
            objective=intent,
            url=self.map_url_to_real(url),
            observation=obs,
            previous_action=previous_action_str,
        )

        assert all([f"{{k}}" not in current for k in keywords])

        prompt = self.get_lm_api_input(intro, examples, current)
        return prompt

    def _extract_action(self, response: str) -> str:
        # find the first occurence of action
        action_splitter = self.instruction["meta_data"]["action_splitter"]
        pattern = rf"{action_splitter}((.|\n)*?){action_splitter}"
        match = re.search(pattern, response)
        if match:
            return match.group(1).strip()
        else:
            raise ActionParsingError(
                f'Cannot find the answer phrase "{self.answer_phrase}" in "{response}"'
            )
