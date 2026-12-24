"""Run Reeve: python -m reeve"""

import uvicorn

from reeve.config import Settings


def main():
    settings = Settings()
    uvicorn.run(
        "reeve.app:app",
        host="0.0.0.0",
        port=settings.port,
        # Invitation links and forwarded addresses would otherwise reach the log.
        access_log=False,
        proxy_headers=True,
        forwarded_allow_ips=settings.trusted_proxies,
        server_header=False,
    )


if __name__ == "__main__":
    main()
