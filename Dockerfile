FROM node:22-slim AS web
WORKDIR /web
COPY frontend/package*.json ./
RUN npm ci
COPY frontend ./
RUN npm run build

FROM python:3.13-slim
WORKDIR /app/backend
COPY backend ./
RUN pip install --no-cache-dir -e . && useradd --create-home app && chown -R app /app
COPY --from=web /web/dist /app/frontend/dist
USER app
EXPOSE 8000
CMD ["uvicorn", "overscope.api:create_app", "--factory", "--host", "0.0.0.0", "--port", "8000"]
