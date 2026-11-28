FROM python:3.12-slim
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY . .
# Inside Docker the frontend reaches the backend over the private network. The port is never published.
ENV HOST=0.0.0.0
CMD ["python", "main.py"]
