FROM python:3.12-slim
WORKDIR /app
COPY requirements.txt .
RUN python -m pip install --no-cache-dir -r requirements.txt && useradd --create-home analyst
COPY *.py *.json ./
COPY public public
ENV PYTHONDONTWRITEBYTECODE=1
USER analyst
EXPOSE 8765
CMD ["python", "server.py", "--container"]
