FROM python:3.11-slim

WORKDIR /app

COPY requirements.txt requirements.txt
RUN pip install --no-cache-dir -r requirements.txt

COPY . .

ENV PORT=8000
ENV ENABLE_HTTPS=0
ENV CAMPAIGNS_DIR=/app/saved_campaigns
ENV LOG_DIR=/app/logs
EXPOSE 8000

RUN mkdir -p /app/logs/ /app/saved_campaigns/

CMD ["/app/run.bash"]


