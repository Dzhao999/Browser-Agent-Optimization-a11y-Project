#!/usr/bin/env python3
"""
Script to remove unused files from the A11y project that are not needed
for the two specific run.py commands and the web app.
"""

import os
import shutil
from pathlib import Path

def remove_file_or_dir(path):
    """Safely remove a file or directory"""
    try:
        if os.path.isfile(path):
            os.remove(path)
            print(f"Removed file: {path}")
        elif os.path.isdir(path):
            shutil.rmtree(path)
            print(f"Removed directory: {path}")
    except Exception as e:
        print(f"Error removing {path}: {e}")

def main():
    # Files that can be safely removed (not needed for the two specific commands or web app)
    files_to_remove = [
        # Test files that are not part of the core functionality
        "debug_accessibility_tree.py",
        "test_json_processor_simple.py", 
        "test_json_logic.py",
        "test_concise_json.py",
        "test_json_processor.py",
        "minimal_example.py",
        
        # Utility scripts not needed for web app
        "parallel_run.sh",
        "prepare.sh", 
        "check_errors.sh",
        
        # Docker and environment files
        "environment_docker/",
        
        # Media and resources
        "media/",
        "resources/",
        
        # GitHub workflows (not needed for deployment)
        ".github/",
        
        # Documentation files
        "CITATION.cff",
        
        # Setup files (not needed for web app)
        "setup.py",
        "setup.cfg",
        
        # Test directories
        "tests/",
        "webarena.egg-info/",
        
        # Evaluation harness (not needed for simple testing)
        "evaluation_harness/",
        
        # Render.py (not needed for web app)
        "render.py",
    ]
    
    # Directories to clean up (remove empty ones)
    dirs_to_check = [
        "results/",
        "results_new/", 
        "log_files/"
    ]
    
    print("Starting cleanup of unused files...")
    print("This will remove files not needed for:")
    print("- run_simple.py (simplified test runner)")
    print("- Web app (pages/, lib/, etc.)")
    print("- Core agent and browser environment")
    print()
    
    # Remove specified files and directories
    for item in files_to_remove:
        if os.path.exists(item):
            remove_file_or_dir(item)
        else:
            print(f"Not found (already removed): {item}")
    
    # Clean up empty directories
    for dir_path in dirs_to_check:
        if os.path.exists(dir_path) and os.path.isdir(dir_path):
            try:
                # Remove all files in these directories
                for root, dirs, files in os.walk(dir_path, topdown=False):
                    for file in files:
                        file_path = os.path.join(root, file)
                        os.remove(file_path)
                        print(f"Removed file: {file_path}")
                
                # Remove empty directories
                for root, dirs, files in os.walk(dir_path, topdown=False):
                    for dir_name in dirs:
                        dir_path_full = os.path.join(root, dir_name)
                        try:
                            os.rmdir(dir_path_full)
                            print(f"Removed empty directory: {dir_path_full}")
                        except OSError:
                            pass  # Directory not empty
                            
            except Exception as e:
                print(f"Error cleaning directory {dir_path}: {e}")
    
    print("\nCleanup completed!")
    print("\nFiles that should remain:")
    print("- run.py (original - kept for reference)")
    print("- run_simple.py (simplified version - main test runner)")
    print("- config_files/ (needed for test configurations)")
    print("- agent/ (needed for prompts and agent logic)")
    print("- browser_env/ (needed for browser automation)")
    print("- llms/ (needed for LMConfig class)")
    print("- requirements.txt (needed for Python dependencies)")
    print("- All web app files (pages/, lib/, styles/, etc.)")
    print("- package.json, package-lock.json (web app dependencies)")
    print("- next.config.js, tailwind.config.js, etc. (web app config)")

if __name__ == "__main__":
    main() 