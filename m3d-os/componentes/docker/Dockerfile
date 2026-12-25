FROM python:3.12-slim
RUN apt-get update && apt-get install -y --no-install-recommends openssl && rm -rf /var/lib/apt/lists/* && pip install --no-cache-dir cryptography
WORKDIR /app
COPY m3d_server.py m3d_auth.py m3d_admin_ext.py m3d_packages.py m3d_hub.py m3d_auth_social.py hub.html m3d_webconv.py m3d_pki.py m3d_run.py console.html m3d_installer.py m3d_agent.py m3d_boot_client.py shell.html ./
COPY docs ./docs
COPY docker/entrypoint.sh /entrypoint.sh
RUN chmod +x /entrypoint.sh && useradd -r m3d && mkdir /data && chown m3d /data
USER m3d
VOLUME /data
EXPOSE 8000 8443 8090
ENTRYPOINT ["/entrypoint.sh"]
