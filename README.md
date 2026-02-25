# A11y Browser Automation Agent

## Installation

```bash
cd a11y
conda create -n a11y
conda activate a11y
pip install -r requirements.txt
pip install -e .
playwright install
```

Configure OpenAI API credentials:
```bash
export OPENAI_API_KEY="sk-..." # Your OpenAI API key
```

## Execution

### 1. Task Configuration Generation (Optional)

Generate predefined task configurations:

```bash
python scripts/generate_test_data.py
```

Output: Populated `config_files/` directory with `{i}.json` task definitions.

### 2. Custom Task Configuration

Create task configuration files in `config_files/` with naming pattern `{i}.json` where `i` is an integer index.

#### Configuration Schema

| Key | Type | Required | Description |
| --- | --- | --- | --- |
| `task_id` | Integer | Yes | Unique task identifier |
| `start_url` | String | Yes | Initial browser navigation target |
| `intent` | String | Yes | Task objective for agent execution |
| `storage_state` | String | No | Path to browser state file (cookies, localStorage, sessionStorage) |
| `geolocation` | Object | No | GPS coordinates for geolocation emulation, e.g., `{"latitude": 37.7749, "longitude": -122.4194}` |

**Example Configuration (`0.json`):**
```json
{
  "task_id": 0,
  "start_url": "https://www.google.com",
  "intent": "Search for information about accessibility testing.",
  "storage_state": null,
  "geolocation": null
}
```

### 3. Agent Execution

Execute agent via `run.py`:

```bash
python run.py [ARGUMENTS]
```

#### Minimal Example

```bash
python run.py \
  --instruction_path agent/prompts/jsons/p_cot_id_actree_2s.json \
  --test_start_idx 0 \
  --test_end_idx 1 \
  --model gpt-4o \
  --result_dir results \
  --render
```

---

## CLI Reference

### General Configuration
- `--render`: Enable browser window visualization during execution
- `--slow_mo`: Millisecond delay between browser operations (default: `0`)
- `--result_dir`: Output directory for execution artifacts (logs, traces, HTML dumps)

### Task Configuration
- `--test_start_idx`: Starting task index (default: `0`)
- `--test_end_idx`: Ending task index, exclusive (default: `1000`)

### Agent Configuration
- `--agent_type`: Agent implementation type (default: `"prompt"`)
- `--instruction_path`: Path to JSON-formatted system prompt
- `--max_steps`: Maximum action steps per episode (default: `30`)
- `--parsing_failure_th`: Consecutive parsing failures threshold before termination (default: `3`)
- `--repeating_action_failure_th`: Consecutive repeated actions threshold before termination (default: `3`)

### LLM Configuration
- `--provider`: LLM provider (default: `"openai"`)
- `--model`: Model identifier (e.g., `"gpt-4o"`, `"gpt-3.5-turbo"`) (default: `"gpt-3.5-turbo-0613"`)
- `--mode`: Generation mode (default: `"chat"`)
- `--temperature`: Sampling temperature (default: `1.0`)
- `--top_p`: Nucleus sampling probability threshold (default: `0.9`)
- `--context_length`: Model context window size (default: `0`)
- `--max_tokens`: Maximum tokens per generation (default: `384`)
- `--stop_token`: Token-based generation termination signal (default: `None`)
- `--max_retry`: LLM request retry attempts on parsing failure (default: `1`)
- `--model_endpoint`: Custom LLM endpoint URL for self-hosted models

### Observation Configuration
- `--observation_type`: Agent observation format: `accessibility_tree`, `html`, `image`, `json` (default: `accessibility_tree`)
- `--current_viewport_only`: Restrict observation to visible viewport content
- `--viewport_width`: Browser viewport width in pixels (default: `1280`)
- `--viewport_height`: Browser viewport height in pixels (default: `720`)
- `--max_obs_length`: Character-level observation truncation limit (default: `1920`)
- `--enable_image_processing`: Enable screenshot-based observations

### Debugging and Tracing
- `--save_trace_enabled`: Enable Playwright trace file generation per task
- `--sleep_after_execution`: Post-action sleep duration in seconds (default: `0.0`)

---

## System Architecture

### Prompt Conversion Pipeline
- **Source Format:** Python files in `agent/prompts/raw/` for development flexibility
- **Target Format:** JSON files in `agent/prompts/jsons/` for runtime consumption
- **Conversion:** Automated by `prepare(args)` in `run.py` → `agent.prompts.to_json.run()`
- **Location:** Conversion logic in `agent/prompts/to_json.py`
- **Behavior:** Auto-executes on `run.py` invocation

### Configuration Storage
- **System Prompts:** `agent/prompts/jsons/*.json` (e.g., `p_cot_id_json_2s.json`)
- **Task Definitions:** `config_files/{i}.json` (e.g., `0.json`, `1.json`)

### Result Management
- **Output Directory:** Specified via `--result_dir` (e.g., `results/`, `results_new/`)
- **Overwrite Behavior:** Re-running with identical `--result_dir` may overwrite or skip existing results
- **Clean Execution:** Delete `--result_dir` contents before new runs or use unique directory names per batch

### Component Reference

| Component | Function |
|-----------|----------|
| `run.py` | Main entrypoint: CLI parsing, prompt preparation, task loading, agent orchestration, logging |
| `agent/prompts/` | Prompt template storage (Python source, JSON compiled) |
| `agent/prompts/to_json.py` | Python-to-JSON prompt compiler |
| `config_files/` | Task configuration repository (one JSON per task) |
| `results/`, `results_new/` | Execution output: logs, traces, HTML snapshots |
| `log_files/` | Structured logs per run (errors, debug output) |
| `browser_env/` | Browser automation layer: actions, observations, environment management |
| `browser_env/envs.py` | `ScriptBrowserEnv` class: browser session lifecycle management |
| `browser_env/actions.py` | Action primitives (click, type, scroll, etc.) |
| `browser_env/helper_functions.py` | Rendering utilities, action serialization |
| `evaluation_harness/` | Task evaluation and performance metrics |
| `scripts/generate_test_data.py` | Task configuration file generator |
| `requirements.txt` | Python dependency manifest |

---

## Execution Flow Example

Command:
```bash
python run.py \
  --instruction_path agent/prompts/jsons/p_cot_id_json_2s.json \
  --test_start_idx 0 \
  --test_end_idx 1 \
  --model gpt-4o \
  --result_dir results_new \
  --observation_type json \
  --render
```

**Execution Sequence:**
1. **CLI Parsing:** `run.py` ingests command-line arguments
2. **Prompt Compilation:** Python prompts → JSON (if source modified)
3. **Task Loading:** Loads `config_files/0.json`
4. **Prompt Loading:** Loads `agent/prompts/jsons/p_cot_id_json_2s.json` as system prompt
5. **Environment Initialization:** Instantiates `ScriptBrowserEnv` from `browser_env/envs.py`
6. **Agent Loop:** Agent executes browser actions based on LLM decisions
7. **Observation Format:** JSON-structured page observations (`--observation_type json`)
8. **Rendering:** Browser window displayed (`--render`)
9. **Artifact Storage:** Logs, traces, HTML dumps saved to `results_new/`
10. **Logging:** Detailed execution logs written to `log_files/`
