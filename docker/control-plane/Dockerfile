# MonitrixDB / dbOne control-plane API + Celery (same image, different command)
FROM python:3.12-slim-bookworm

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PROM_SD_DIR=/prometheus_sd \
    ANSIBLE_CONFIG=/opt/dbOne/config-ansible/ansible.cfg

RUN apt-get update && apt-get install -y --no-install-recommends \
      build-essential \
      curl \
      ca-certificates \
      gnupg \
      openssh-client \
      sshpass \
      git \
      libpq-dev \
      default-libmysqlclient-dev \
      pkg-config \
    && install -m 0755 -d /etc/apt/keyrings \
    && curl -fsSL https://download.docker.com/linux/debian/gpg | gpg --dearmor -o /etc/apt/keyrings/docker.gpg \
    && chmod a+r /etc/apt/keyrings/docker.gpg \
    && echo "deb [arch=$(dpkg --print-architecture) signed-by=/etc/apt/keyrings/docker.gpg] https://download.docker.com/linux/debian bookworm stable" > /etc/apt/sources.list.d/docker.list \
    && apt-get update \
    && apt-get install -y --no-install-recommends docker-ce-cli docker-compose-plugin \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /opt/dbOne/control-plane

COPY control-plane/requirements.txt /opt/dbOne/control-plane/requirements.txt
RUN pip install --upgrade pip && pip install -r requirements.txt

COPY control-plane /opt/dbOne/control-plane
COPY config-ansible /opt/dbOne/config-ansible
COPY docker/control-plane/entrypoint.sh /entrypoint.sh
RUN chmod +x /entrypoint.sh \
    && mkdir -p /prometheus_sd /root/.ssh /opt/dbOne/ssh-keys \
    && chmod 700 /root/.ssh /opt/dbOne/ssh-keys

EXPOSE 8000
ENTRYPOINT ["/entrypoint.sh"]
CMD ["api"]
