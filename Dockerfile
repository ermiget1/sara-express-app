FROM python:3.11-slim

WORKDIR /app

# Install system dependencies
RUN apt-get update && apt-get install -y --no-install-recommends \
    build-essential \
    && rm -rf /var/lib/apt/lists/*

# Install python dependencies
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# Copy application files
COPY . .

# Ensure database is seeded with Selamu and Ermyas settlements
RUN python -c "import database; database.init_db()" && \
    python seed_1099_data.py && \
    python excel_generator.py

EXPOSE 8000

ENV PORT=8000
CMD uvicorn app:app --host 0.0.0.0 --port ${PORT:-8000}
