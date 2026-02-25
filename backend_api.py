#!/usr/bin/env python3
"""
Simple Flask API wrapper for run_simple.py
This can be deployed to services that support Playwright (Railway, Render, etc.)
"""

from flask import Flask, request, jsonify, send_from_directory
from flask_cors import CORS
import subprocess
import json
import tempfile
import os
import sys
from pathlib import Path
import traceback
import logging

# Configure logging to be unbuffered and write to stdout
logging.basicConfig(level=logging.INFO, format='%(asctime)s - %(levelname)s - %(message)s', stream=sys.stdout)

app = Flask(__name__)
CORS(app)  # Allow cross-origin requests from the frontend

@app.route('/health', methods=['GET'])
def health_check():
    """Health check endpoint to verify that the service is running."""
    return jsonify({'status': 'healthy', 'message': 'Python backend is running'})

@app.route('/run-test', methods=['POST'])
def run_test():
    """Run a test using run_simple.py"""
    try:
        data = request.json
        if not data:
            app.logger.error("Invalid JSON received")
            return jsonify({'error': 'Invalid JSON'}), 400

        test_type = data.get('testType')
        config = data.get('config', {})
        test_id = data.get('testId', 'unknown')
        
        if not all([test_type, config, test_id]):
            app.logger.error(f"Missing parameters in request: {data}")
            return jsonify({'error': 'Missing parameters'}), 400

        app.logger.info(f"Received request for testType: {test_type}")
        app.logger.info(f"Using config: {config}")
        app.logger.info(f"Using testId: {test_id}")
        
        # Determine the command based on test type
        if test_type == 'json':
            cmd = [
                'python', 'run_simple.py',
                '--instruction_path', config.get('instructionPath', 'agent/prompts/jsons/p_cot_id_json_2s.json'),
                '--test_start_idx', str(config.get('testStartIdx', 0)),
                '--test_end_idx', str(config.get('testEndIdx', 1)),
                '--model', config.get('model', 'gpt-4o'),
                '--result_dir', 'results',
                '--enable_awi'  # Enable hardcoded JSON for JSON tests
            ]
        elif test_type == 'accessibility_tree':
            cmd = [
                'python', 'run_simple.py',
                '--instruction_path', config.get('instructionPath', 'agent/prompts/jsons/p_cot_id_actree_2s.json'),
                '--test_start_idx', str(config.get('testStartIdx', 1)),
                '--test_end_idx', str(config.get('testEndIdx', 2)),
                '--model', config.get('model', 'gpt-4o'),
                '--result_dir', 'results'
                # No --enable_awi flag for accessibility tree tests
            ]
        else:
            return jsonify({"error": "Invalid test type"}), 400
        
        if config.get('enableAwi', False):
            cmd.append('--enable_awi')

        app.logger.info(f"Executing command: {' '.join(cmd)}")
        
        # Run the test
        result = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            cwd=os.getcwd(),
            timeout=300  # 5 minute timeout
        )
        
        app.logger.info(f"Subprocess finished with return code: {result.returncode}")
        app.logger.info(f"Subprocess stdout: {result.stdout}")
        app.logger.error(f"Subprocess stderr: {result.stderr}")
        
        if result.returncode != 0:
            # Log the failure before raising the exception
            error_message = f"run_simple.py failed with exit code {result.returncode}: {result.stderr}"
            app.logger.error(error_message)
            raise Exception(error_message)
        
        # Try to read the result file
        result_file = Path('results') / f"result_{config.get('testStartIdx', 0)}.json"
        
        if result_file.exists():
            with open(result_file, 'r') as f:
                result_data = json.load(f)
            
            app.logger.info(f"Test {test_id} completed successfully and result file loaded.")
            return jsonify({
                "success": True,
                "finalUrl": result_data.get('finalUrl', ''),
                "finalTitle": result_data.get('finalTitle', ''),
                "htmlContent": result_data.get('htmlContent', ''),
                "tokenUsage": result_data.get('tokenUsage', {
                    'prompt_tokens': 0,
                    'completion_tokens': 0,
                    'total_tokens': 0
                }),
                "runtime": result_data.get('runtime', 0),
                "steps": result_data.get('steps', 0),
                "taskId": result_data.get('taskId', 0),
                "intent": result_data.get('intent', '')
            })
        else:
            # If no result file, return basic success response
            app.logger.error(f"Result file not found: {result_file}")
            # Also list files in results dir for debugging
            files_in_results = list(Path('results').glob('*'))
            app.logger.error(f"Files in results directory: {files_in_results}")
            return jsonify({
                "success": False,
                "finalUrl": "http://localhost:3000",
                "finalTitle": "Test completed",
                "htmlContent": "<html><body><h1>Test completed successfully</h1></body></html>",
                "tokenUsage": {
                    'prompt_tokens': 0,
                    'completion_tokens': 0,
                    'total_tokens': 0
                },
                "runtime": 0,
                "steps": 0,
                "message": "Test completed but no result file found"
            }), 500
            
    except subprocess.TimeoutExpired:
        app.logger.error(f"Test {test_id} timed out after 5 minutes.")
        return jsonify({
            "success": False,
            "error": "Test timed out after 5 minutes"
        }), 408
    except Exception as e:
        app.logger.exception("An error occurred in /run-test endpoint")
        return jsonify({
            "success": False,
            "error": str(e)
        }), 500

@app.route('/test', methods=['GET'])
def test_endpoint():
    """Simple test endpoint"""
    return jsonify({
        "message": "Python backend is working!",
        "available_tests": ["json", "accessibility_tree"]
    })

# The following block is removed because Gunicorn will run the app directly.
# if __name__ == '__main__':
#     # Ensure the results directory exists
#     if not Path(RESULTS_DIR).exists():
#         Path(RESULTS_DIR).mkdir(parents=True)
#     app.run(host='0.0.0.0', port=8000, debug=True) 