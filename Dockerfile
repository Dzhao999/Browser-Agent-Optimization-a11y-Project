FROM python:3.11-slim

WORKDIR /app

# Install git for dependency installation, and other basic tools.
# This also updates the package lists.
RUN apt-get update && apt-get install -y --no-install-recommends \
    git \
    wget \
    gnupg \
    && rm -rf /var/lib/apt/lists/*

# Copy requirements first for better caching
COPY requirements_backend.txt .

# Install Python dependencies from requirements file
# This will install playwright among other things
RUN pip install --no-cache-dir -r requirements_backend.txt

# Let Playwright install its own system-level dependencies.
# This is the recommended, most reliable method.
# It will run apt-get internally with the correct packages.
RUN playwright install --with-deps

# Copy the rest of the application code
COPY . .

# Expose a port for documentation, but the dynamic $PORT from Render will be used at runtime.
EXPOSE 8000

# Use Gunicorn to run the application.
# The "shell form" of CMD is used here to allow the $PORT variable to be substituted.
CMD gunicorn --bind 0.0.0.0:$PORT --workers 1 --timeout 300 --log-level info --access-logfile - --error-logfile - backend_api:app 