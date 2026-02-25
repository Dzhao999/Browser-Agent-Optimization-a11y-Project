## Prompt File Naming Convention

Filename schema: `{description}.{action_space}.{observation_space}.json`

**Components:**
- `description`: Prompt strategy identifier (e.g., `p_cot_id` for chain-of-thought with ID)
- `action_space`: Action representation format
- `observation_space`: Observation format (e.g., `json`, `actree` for accessibility tree)
- `2s`: Additional suffix indicating prompt variant or version
