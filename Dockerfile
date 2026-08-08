FROM python:3.12-slim
WORKDIR /app
RUN pip install edge-tts
COPY app.py .
EXPOSE 8765
CMD ["python", "app.py"]
