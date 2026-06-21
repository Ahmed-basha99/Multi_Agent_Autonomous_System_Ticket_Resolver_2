# 1. Pin the exact Python version to match your conda environment
FROM python:3.10.4-slim

# Prevent Python from writing .pyc files and force stdout logging
ENV PYTHONDONTWRITEBYTECODE=1
ENV PYTHONUNBUFFERED=1
ENV PYTHONPATH="/app"
ENV PATH="/home/python/.local/bin:${PATH}"
WORKDIR /app

# 2. Lock pip to your exact requested version before doing anything else
# RUN pip install --no-cache-dir pip==26.1.1
RUN pip install  pip==26.1.1

# Install project dependencies
COPY requirements.txt .
# RUN pip install --no-cache-dir -r requirements.txt
RUN pip install -r requirements.txt

# Copy the rest of your project into the container
COPY . .