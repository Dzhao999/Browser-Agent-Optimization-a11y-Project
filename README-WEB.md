# A11y Web Interface

Web-based comparative testing interface for A11y browser automation framework.

## Core Features

- **Dual Test Modes:** JSON observation vs. Accessibility Tree observation
- **Parallel Execution:** Side-by-side comparative testing
- **Real-time Metrics:** Runtime, token consumption, cost tracking, step count
- **HTML Result Inspection:** Post-execution page state visualization
- **Cost Analytics:** Automated OpenAI token-based cost calculation

## Setup

### 1. Dependency Installation

```bash
npm install
```

### 2. Environment Configuration

```bash
cp env.example .env.local
```

Edit `.env.local`:

```bash
OPENAI_API_KEY=sk-...
```

### 3. Development Server

```bash
npm run dev
```

Navigate to [http://localhost:3000](http://localhost:3000).

## Test Specifications

### JSON Observation Test
- **Prompt:** `p_cot_id_json_2s.json`
- **Observation Format:** JSON-structured page representation
- **Configuration:** `config_files/0.json`
- **Task:** Purchase medium white shirt, extract order number

### Accessibility Tree Test
- **Prompt:** `p_cot_id_actree_2s.json`
- **Observation Format:** Accessibility tree representation
- **Configuration:** `config_files/1.json`
- **Task:** Price query for Men's Loose Linen-Blend Pull-On Pant

## Deployment

### Vercel

```bash
npm i -g vercel
vercel
```

Configure environment variables in Vercel dashboard:
- `OPENAI_API_KEY`: OpenAI API key

### Alternative Platforms

Compatible with any Next.js hosting platform:

- **Netlify:** GitHub repository integration
- **Railway:** Railway CLI deployment
- **DigitalOcean App Platform:** GitHub repository integration

## Interface Usage

1. **Single Test Execution:** Click "Run JSON Test" or "Run A11y Test"
2. **Comparative Execution:** Click "Run Both Tests" for parallel execution
3. **Results Inspection:** View metrics in results list
4. **HTML Inspection:** Click "View HTML Result" for final page state
5. **Comparison Analysis:** Side-by-side metrics in comparative section

## System Architecture

```
├── pages/
│   ├── index.tsx              # Primary UI interface
│   ├── _app.tsx              # Next.js application wrapper
│   └── api/
│       └── run-test.ts       # Test execution API endpoint
├── lib/
│   ├── test-runner.ts        # Core test execution logic
│   └── cost-calculator.ts    # Token-based cost calculation
├── styles/
│   └── globals.css           # Global stylesheet
└── vercel.json              # Vercel deployment configuration
```

## API Specification

### `POST /api/run-test`

Execute test and return execution artifacts.

**Request:**
```json
{
  "testType": "json" | "accessibility_tree"
}
```

**Response:**
```json
{
  "id": "test-id",
  "testType": "json",
  "status": "completed",
  "runtime": 15000,
  "tokenUsage": {
    "prompt_tokens": 1000,
    "completion_tokens": 500,
    "total_tokens": 1500
  },
  "cost": 0.025,
  "finalUrl": "https://example.com",
  "htmlContent": "<html>...</html>",
  "steps": 5,
  "success": true
}
```

## Cost Calculation

Token-based pricing (per 1M tokens):

| Model | Prompt Tokens | Completion Tokens |
|-------|--------------|-------------------|
| GPT-4o | $5 | $15 |
| GPT-4o-mini | $0.15 | $0.6 |
| GPT-4 | $30 | $60 |
| GPT-3.5-turbo | $1.5 | $2 |

## Platform Constraints

- **Execution Timeout:** 60-second Vercel serverless function limit
- **Binary Size:** ~300MB Playwright browser binaries
- **Memory Overhead:** Significant per-test memory consumption
- **Network Dependency:** Tests target localhost URLs

## Troubleshooting

### Common Failures

| Issue | Resolution |
|-------|------------|
| `OPENAI_API_KEY not set` | Verify environment variable configuration |
| `Test timeout` | Complex tasks exceed 60-second function limit |
| `Browser launch failed` | Verify Playwright installation: `npx playwright install` |
| `Invalid test type` | Use `"json"` or `"accessibility_tree"` only |

### Development Debug Protocol

- Execute `npm run dev` for local hot-reload development
- Inspect browser console for client-side errors
- Monitor Vercel function logs for API-level failures
- Start with minimal task complexity for validation

## Roadmap

- [ ] Persistent storage integration (Vercel KV)
- [ ] Binary storage for artifacts (Vercel Blob)
- [ ] WebSocket-based real-time progress streaming
- [ ] Dynamic test configuration UI
- [ ] CSV/JSON result export
- [ ] Performance regression tracking
- [ ] Visual HTML diff comparison

## Contributing

1. Fork repository
2. Create feature branch: `git checkout -b feature/your-feature`
3. Implement changes with test coverage
4. Validate locally: `npm run dev`
5. Submit pull request with detailed description

## License

Inherits license from parent A11y project.
