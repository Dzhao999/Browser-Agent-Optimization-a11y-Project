"""Simplified script to run the two specific test configurations"""
import argparse
import json
import logging
import os
import time
from pathlib import Path

import openai

from agent import construct_agent
from browser_env import (
    Action,
    ActionTypes,
    ScriptBrowserEnv,
    StateInfo,
    Trajectory,
    create_stop_action,
)
from browser_env.actions import is_equivalent
from browser_env.helper_functions import (
    RenderHelper,
    get_action_description,
)

# Set up logging
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

def early_stop(
    trajectory: Trajectory, max_steps: int, thresholds: dict[str, int]
) -> tuple[bool, str]:
    """Check whether need to early stop"""
    num_steps = (len(trajectory) - 1) / 2
    if num_steps >= max_steps:
        return True, f"Reach max steps {max_steps}"

    last_k_actions: list[Action]
    action_seq: list[Action]

    # Case: parsing failure for k times
    k = thresholds["parsing_failure"]
    last_k_actions = trajectory[1::2][-k:]  # type: ignore[assignment]
    if len(last_k_actions) >= k:
        if all(
            [
                action["action_type"] == ActionTypes.NONE
                for action in last_k_actions
            ]
        ):
            return True, f"Failed to parse actions for {k} times"

    # Case: same action for k times
    k = thresholds["repeating_action"]
    last_k_actions = trajectory[1::2][-k:]  # type: ignore[assignment]
    action_seq = trajectory[1::2]  # type: ignore[assignment]

    if len(action_seq) == 0:
        return False, ""

    last_action: Action = action_seq[-1]

    if last_action["action_type"] != ActionTypes.TYPE:
        if len(last_k_actions) >= k:
            if all(
                [
                    is_equivalent(action, last_action)
                    for action in last_k_actions
                ]
            ):
                return True, f"Same action for {k} times"
    else:
        if (
            sum([is_equivalent(action, last_action) for action in action_seq])
            >= k
        ):
            return True, f"Same typing action for {k} times"

    return False, ""

def run_single_test(
    instruction_path: str,
    test_start_idx: int,
    model: str,
    result_dir: str,
    render: bool = False,
    enable_awi: bool = False
) -> dict:
    """Run a single test with the specified configuration"""
    
    # Set up environment
    # For JSON instruction paths, we need accessibility_tree so AWI can intercept and replace with hardcoded JSON
    observation_type = "accessibility_tree"
    print(f"DEBUG: observation_type = {observation_type}")
    print(f"DEBUG: enable_awi = {enable_awi}")
    
    env = ScriptBrowserEnv(
        headless=not render,
        slow_mo=0,
        observation_type=observation_type,
        current_viewport_only=False,
        viewport_size={"width": 1280, "height": 720},
        save_trace_enabled=False,
        sleep_after_execution=2.0,
        enable_image_processing=False,
    )

    # Load config file
    config_file = f"config_files/{test_start_idx}.json"
    with open(config_file) as f:
        config = json.load(f)
        intent = config["intent"]
        task_id = config["task_id"]

    logger.info(f"[Config file]: {config_file}")
    logger.info(f"[Intent]: {intent}")

    # Create args object for construct_agent
    args = argparse.Namespace()
    args.agent_type = "prompt"
    args.instruction_path = instruction_path
    args.provider = "openai"
    args.model = model
    args.mode = "chat"
    args.temperature = 1.0
    args.top_p = 0.9
    args.context_length = 0
    args.max_tokens = 384
    args.stop_token = None
    args.max_retry = 1
    args.max_obs_length = 1920
    args.action_set_tag = "id_accessibility_tree"

    # Set up agent using the same method as original run.py
    agent = construct_agent(args)

    # Enable AWI (hardcoded JSON) if requested
    if enable_awi and hasattr(agent, 'prompt_constructor'):
        agent.prompt_constructor.awi = True
        print(f"DEBUG: Set agent.prompt_constructor.awi = True")
    else:
        print(f"DEBUG: AWI not enabled (enable_awi={enable_awi}, has_prompt_constructor={hasattr(agent, 'prompt_constructor')})")

    agent.reset(config_file)
    trajectory: Trajectory = []
    obs, info = env.reset(options={"config_file": config_file})
    state_info: StateInfo = {"observation": obs, "info": info}
    trajectory.append(state_info)

    meta_data = {"action_history": ["None"]}
    max_steps = 30
    early_stop_thresholds = {"parsing_failure": 3, "repeating_action": 3}

    start_time = time.time()
    steps = 0

    while True:
        early_stop_flag, stop_info = early_stop(
            trajectory, max_steps, early_stop_thresholds
        )

        if early_stop_flag:
            action = create_stop_action(f"Early stop: {stop_info}")
        else:
            try:
                action = agent.next_action(
                    trajectory, intent, meta_data=meta_data
                )
            except ValueError as e:
                action = create_stop_action(f"ERROR: {str(e)}")

        trajectory.append(action)
        steps += 1

        action_str = get_action_description(
            action,
            state_info["info"]["observation_metadata"],
            action_set_tag=args.action_set_tag,
            prompt_constructor=agent.prompt_constructor
        )
        meta_data["action_history"].append(action_str)

        if action["action_type"] == ActionTypes.STOP:
            break

        obs, _, terminated, _, info = env.step(action)
        state_info = {"observation": obs, "info": info}
        trajectory.append(state_info)

        if terminated:
            trajectory.append(create_stop_action(""))
            break

    end_time = time.time()
    runtime = end_time - start_time

    # Get final page state
    final_url = env.page.url
    final_title = env.page.title()
    html_content = env.page.content()

    # Get token usage
    token_usage = getattr(agent, 'usage_stats', {
        'prompt_tokens': 0,
        'completion_tokens': 0,
        'total_tokens': 0
    })

    # Calculate cost
    prompt_cost = token_usage['prompt_tokens'] * 0.000005
    completion_cost = token_usage['completion_tokens'] * 0.000015
    total_cost = prompt_cost + completion_cost

    env.close()

    return {
        'success': True,
        'runtime': runtime * 1000,  # Convert to milliseconds
        'tokenUsage': token_usage,
        'cost': total_cost,
        'finalUrl': final_url,
        'finalTitle': final_title,
        'htmlContent': html_content,
        'steps': steps,
        'taskId': task_id,
        'intent': intent
    }

def main():
    parser = argparse.ArgumentParser(description="Run simplified A11y tests")
    parser.add_argument("--instruction_path", required=True, help="Path to instruction JSON")
    parser.add_argument("--test_start_idx", type=int, default=0, help="Test start index")
    parser.add_argument("--test_end_idx", type=int, default=1, help="Test end index")
    parser.add_argument("--model", default="gpt-4o", help="Model to use")
    parser.add_argument("--result_dir", default="results", help="Result directory")
    parser.add_argument("--render", action="store_true", help="Render browser")
    parser.add_argument("--enable_awi", action="store_true", help="Enable hardcoded JSON (AWI)")
    
    args = parser.parse_args()

    # Create result directory
    Path(args.result_dir).mkdir(parents=True, exist_ok=True)

    try:
        result = run_single_test(
            instruction_path=args.instruction_path,
            test_start_idx=args.test_start_idx,
            model=args.model,
            result_dir=args.result_dir,
            render=args.render,
            enable_awi=args.enable_awi
        )
        
        print(f"Test completed successfully!")
        print(f"Runtime: {result['runtime']:.2f}ms")
        print(f"Cost: ${result['cost']:.4f}")
        print(f"Tokens: {result['tokenUsage']['total_tokens']}")
        print(f"Steps: {result['steps']}")
        print(f"Final URL: {result['finalUrl']}")
        
        # Save result to file
        result_file = Path(args.result_dir) / f"result_{args.test_start_idx}.json"
        with open(result_file, 'w') as f:
            json.dump(result, f, indent=2)
        
        print(f"Result saved to: {result_file}")
        
    except Exception as e:
        logger.error(f"Test failed: {e}")
        raise

if __name__ == "__main__":
    main() 