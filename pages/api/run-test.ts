import { NextApiRequest, NextApiResponse } from 'next';
import { CostCalculator } from '../../lib/cost-calculator';

export default async function handler(req: NextApiRequest, res: NextApiResponse) {
  if (req.method !== 'POST') {
    return res.status(405).json({ error: 'Method not allowed' });
  }

  const { testType } = req.body; // 'json' or 'accessibility_tree'
  
  if (!testType || !['json', 'accessibility_tree'].includes(testType)) {
    return res.status(400).json({ error: 'Invalid test type. Must be "json" or "accessibility_tree"' });
  }

  const testId = `test-${testType}-${Date.now()}-${Math.random().toString(36).substr(2, 9)}`;
  const startTime = Date.now();

  // Define test configurations
  const testConfigs = {
    json: {
      instructionPath: 'agent/prompts/jsons/p_cot_id_json_2s.json',
      testStartIdx: 0,
      testEndIdx: 1,
      model: 'gpt-4o',
      enableAwi: true
    },
    accessibility_tree: {
      instructionPath: 'agent/prompts/jsons/p_cot_id_actree_2s.json',
      testStartIdx: 1,
      testEndIdx: 2,
      model: 'gpt-4o',
      enableAwi: false
    }
  };

  const config = testConfigs[testType as keyof typeof testConfigs];

  try {
    console.log(`Starting ${testType} test with ID: ${testId}`);
    console.log(`AWI enabled: ${config.enableAwi}`);
    
    // Call the Python backend
    const pythonBackendUrl = process.env.PYTHON_BACKEND_URL || 'http://localhost:8000';
    
    const response = await fetch(`${pythonBackendUrl}/run-test`, {
      method: 'POST',
      headers: {
        'Content-Type': 'application/json',
      },
      body: JSON.stringify({
        testType,
        config,
        testId
      }),
    });

    if (!response.ok) {
      throw new Error(`Python backend error: ${response.statusText}`);
    }

    const result = await response.json();

    // Calculate runtime
    const runtime = Date.now() - startTime;

    // Calculate cost
    const costBreakdown = CostCalculator.calculateCost(result.tokenUsage, config.model);

    // Create result data
    const resultData = {
      id: testId,
      testType,
      status: result.success ? 'completed' : 'failed',
      runtime,
      tokenUsage: result.tokenUsage,
      cost: costBreakdown.totalCost,
      costBreakdown,
      finalUrl: result.finalUrl,
      finalTitle: result.finalTitle,
      htmlContent: result.htmlContent,
      completedAt: new Date().toISOString(),
      success: result.success,
      error: result.error || null,
      steps: result.steps,
      config: config
    };

    console.log(`Test ${testId} completed in ${runtime}ms with ${result.tokenUsage.total_tokens} tokens`);

    res.status(200).json(resultData);

  } catch (error) {
    const runtime = Date.now() - startTime;
    console.error(`Test ${testId} failed:`, error);
    
    const errorData = {
      id: testId,
      testType,
      status: 'failed',
      runtime,
      error: error instanceof Error ? error.message : 'Unknown error',
      completedAt: new Date().toISOString(),
      success: false,
      steps: 0,
      config: config
    };

    res.status(500).json(errorData);
  }
} 