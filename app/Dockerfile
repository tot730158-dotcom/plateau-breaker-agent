FROM python:3.12-slim
WORKDIR /app
COPY plateau_engine.py seed_data.py seed_run.py loop.py ui.py webhook_receiver.py server.py token_store.py user_store.py product.py ./
RUN mkdir -p state
ENV PORT=8080
CMD ["python3", "server.py"]
