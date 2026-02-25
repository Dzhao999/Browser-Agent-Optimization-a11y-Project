import { useState, useEffect } from 'react';
import { CostCalculator } from '../lib/cost-calculator';

interface TestResult {
  id: string;
  testType: 'json' | 'accessibility_tree';
  status: 'completed' | 'failed' | 'running';
  runtime?: number;
  tokenUsage?: any;
  cost?: number;
  costBreakdown?: any;
  finalUrl?: string;
  htmlContent?: string;
  completedAt?: string;
  error?: string;
  steps?: number;
}

export default function Home() {
  const [runningTests, setRunningTests] = useState<Set<string>>(new Set());
  const [results, setResults] = useState<TestResult[]>([]);

  const getTestConfig = (testType: 'json' | 'accessibility_tree') => {
    return testType === 'json' ? {
      name: 'JSON Observation Test',
      description: 'Uses JSON structure observation with p_cot_id_json_2s.json prompt',
      config: 'Test 0 (config_files/0.json)',
      color: 'blue'
    } : {
      name: 'Accessibility Tree Test',
      description: 'Uses accessibility tree observation with p_cot_id_actree_2s.json prompt',
      config: 'Test 1 (config_files/1.json)',
      color: 'green'
    };
  };

  const runTest = async (testType: 'json' | 'accessibility_tree') => {
    setRunningTests(prev => new Set(prev).add(testType));
    
    try {
      const response = await fetch('/api/run-test', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ testType })
      });
      
      if (!response.ok) {
        throw new Error(`HTTP error! status: ${response.status}`);
      }
      
      const result = await response.json();
      setResults(prev => [result, ...prev]);
    } catch (error) {
      console.error('Test failed:', error);
      // Add error result to the list
      const errorResult: TestResult = {
        id: `error-${Date.now()}`,
        testType,
        status: 'failed',
        error: error instanceof Error ? error.message : 'Unknown error',
        completedAt: new Date().toISOString()
      };
      setResults(prev => [errorResult, ...prev]);
    } finally {
      setRunningTests(prev => {
        const newSet = new Set(prev);
        newSet.delete(testType);
        return newSet;
      });
    }
  };

  const runBothTests = async () => {
    // Run JSON test first
    await runTest('json');
    // Wait a bit then run accessibility tree test
    setTimeout(() => runTest('accessibility_tree'), 2000);
  };

  const viewHtmlResult = (htmlContent: string, testId: string) => {
    // Create a new window/tab with the HTML content
    const newWindow = window.open('', '_blank');
    if (newWindow) {
      newWindow.document.write(htmlContent);
      newWindow.document.close();
    }
  };

  return (
    <div className="min-h-screen bg-gray-50">
      <div className="max-w-6xl mx-auto py-8 px-4">
        <h1 className="text-3xl font-bold text-gray-900 mb-8 text-center">
          A11y Comparative Test Runner
        </h1>

        {/* Test Configuration Buttons */}
        <div className="grid grid-cols-1 md:grid-cols-2 gap-6 mb-8">
          {/* JSON Test */}
          <div className="bg-white rounded-lg shadow p-6">
            <h2 className="text-xl font-semibold text-gray-900 mb-2">
              {getTestConfig('json').name}
            </h2>
            <p className="text-gray-600 mb-4 text-sm">
              {getTestConfig('json').description}
            </p>
            <p className="text-gray-500 mb-4 text-xs">
              Config: {getTestConfig('json').config}
            </p>
            <button
              onClick={() => runTest('json')}
              disabled={runningTests.has('json')}
              className="w-full bg-blue-600 text-white py-3 px-4 rounded-lg disabled:opacity-50 disabled:cursor-not-allowed font-medium hover:bg-blue-700 transition-colors"
            >
              {runningTests.has('json') ? 'Running JSON Test...' : 'Run JSON Test'}
            </button>
          </div>

          {/* Accessibility Tree Test */}
          <div className="bg-white rounded-lg shadow p-6">
            <h2 className="text-xl font-semibold text-gray-900 mb-2">
              {getTestConfig('accessibility_tree').name}
            </h2>
            <p className="text-gray-600 mb-4 text-sm">
              {getTestConfig('accessibility_tree').description}
            </p>
            <p className="text-gray-500 mb-4 text-xs">
              Config: {getTestConfig('accessibility_tree').config}
            </p>
            <button
              onClick={() => runTest('accessibility_tree')}
              disabled={runningTests.has('accessibility_tree')}
              className="w-full bg-green-600 text-white py-3 px-4 rounded-lg disabled:opacity-50 disabled:cursor-not-allowed font-medium hover:bg-green-700 transition-colors"
            >
              {runningTests.has('accessibility_tree') ? 'Running A11y Test...' : 'Run A11y Test'}
            </button>
          </div>
        </div>

        {/* Run Both Tests Button */}
        <div className="bg-white rounded-lg shadow p-6 mb-8">
          <h3 className="text-lg font-semibold text-gray-900 mb-2 text-center">
            Run Comparative Test
          </h3>
          <p className="text-gray-600 mb-4 text-center text-sm">
            Run both tests sequentially for comparison
          </p>
          <button
            onClick={runBothTests}
            disabled={runningTests.size > 0}
            className="w-full bg-purple-600 text-white py-3 px-4 rounded-lg disabled:opacity-50 disabled:cursor-not-allowed font-medium hover:bg-purple-700 transition-colors"
          >
            {runningTests.size > 0 ? 'Tests Running...' : 'Run Both Tests'}
          </button>
        </div>

        {/* Results List */}
        <div className="bg-white rounded-lg shadow">
          <div className="px-6 py-4 border-b border-gray-200">
            <h2 className="text-xl font-semibold text-gray-900">Test Results</h2>
          </div>
          
          <div className="divide-y divide-gray-200">
            {results.length === 0 ? (
              <div className="p-6 text-center text-gray-500">
                No tests run yet. Click a button above to start testing.
              </div>
            ) : (
              results.map((result) => (
                <div key={result.id} className="p-6">
                  <div className="flex justify-between items-start mb-4">
                    <div>
                      <h3 className="text-lg font-medium text-gray-900">
                        {getTestConfig(result.testType).name}
                      </h3>
                      <p className="text-sm text-gray-500">
                        {result.completedAt && new Date(result.completedAt).toLocaleString()}
                      </p>
                      <p className="text-xs text-gray-400">
                        ID: {result.id}
                      </p>
                    </div>
                    
                    <div className="flex items-center space-x-2">
                      <span className={`px-2 py-1 rounded text-xs font-medium ${
                        result.testType === 'json' ? 'bg-blue-100 text-blue-800' : 'bg-green-100 text-green-800'
                      }`}>
                        {result.testType === 'json' ? 'JSON' : 'A11y'}
                      </span>
                      <span className={`px-3 py-1 rounded-full text-sm font-medium ${
                        result.status === 'completed' ? 'bg-green-100 text-green-800' :
                        result.status === 'failed' ? 'bg-red-100 text-red-800' :
                        'bg-yellow-100 text-yellow-800'
                      }`}>
                        {result.status}
                      </span>
                    </div>
                  </div>

                  {result.status === 'completed' && (
                    <div className="grid grid-cols-1 md:grid-cols-4 gap-4 text-sm mb-4">
                      <div>
                        <span className="font-medium">Runtime:</span> {result.runtime}ms
                      </div>
                      <div>
                        <span className="font-medium">Cost:</span> {CostCalculator.formatCost(result.cost || 0)}
                      </div>
                      <div>
                        <span className="font-medium">Tokens:</span> {CostCalculator.formatTokens(result.tokenUsage?.total_tokens || 0)}
                      </div>
                      <div>
                        <span className="font-medium">Steps:</span> {result.steps || 0}
                      </div>
                    </div>
                  )}

                  {result.error && (
                    <div className="mt-4 p-3 bg-red-50 border border-red-200 rounded">
                      <p className="text-red-800 text-sm">{result.error}</p>
                    </div>
                  )}

                  {result.htmlContent && (
                    <div className="mt-4 space-y-2">
                      <button
                        onClick={() => viewHtmlResult(result.htmlContent!, result.id)}
                        className="text-blue-600 hover:underline text-sm font-medium"
                      >
                        View HTML Result →
                      </button>
                      {result.finalUrl && (
                        <div className="text-sm text-gray-600">
                          Final URL: <a href={result.finalUrl} target="_blank" rel="noopener noreferrer" 
                                       className="text-blue-600 hover:underline break-all">
                            {result.finalUrl}
                          </a>
                        </div>
                      )}
                    </div>
                  )}
                </div>
              ))
            )}
          </div>
        </div>

        {/* Comparative Analysis */}
        {results.length >= 2 && (
          <div className="mt-8 bg-white rounded-lg shadow">
            <div className="px-6 py-4 border-b border-gray-200">
              <h2 className="text-xl font-semibold text-gray-900">Comparative Analysis</h2>
            </div>
            <div className="p-6">
              <div className="grid grid-cols-1 md:grid-cols-2 gap-6">
                {results.slice(0, 2).map((result) => (
                  <div key={result.id} className="bg-gray-50 p-4 rounded">
                    <h3 className="font-medium text-gray-900 mb-3">
                      {getTestConfig(result.testType).name}
                    </h3>
                    <div className="space-y-2 text-sm">
                      <div><span className="font-medium">Runtime:</span> {result.runtime}ms</div>
                      <div><span className="font-medium">Cost:</span> {CostCalculator.formatCost(result.cost || 0)}</div>
                      <div><span className="font-medium">Tokens:</span> {CostCalculator.formatTokens(result.tokenUsage?.total_tokens || 0)}</div>
                      <div><span className="font-medium">Steps:</span> {result.steps || 0}</div>
                      <div><span className="font-medium">Status:</span> {result.status}</div>
                    </div>
                  </div>
                ))}
              </div>
            </div>
          </div>
        )}
      </div>
    </div>
  );
} 