# Run the prepared prototype with Docker Compose

Use a Docker Engine with Linux containers and the Compose plugin. From the repository root, prepare district data, detection, models and evaluation using the README. Compose mounts those artifacts and leaves the audit/cache directory writable. The browser reaches both the UI and API through the frontend’s local nginx endpoint. [Project quickstart](../README.md)

~~~sh
docker compose config --quiet
docker compose up --build
~~~

Open the dashboard on port 8080. The API health endpoint also listens on port 8000 on the host. Set `MONSOON_DOCKER_WEB_PORT` or `MONSOON_DOCKER_API_PORT` in the shell to avoid a local port conflict. The default frontend points to `/api/v1` on the same host, and nginx forwards that prefix and the chat event stream. The health check waits for the prepared models and the weather runtime.

If readiness fails, run `docker compose logs backend` and check the artifact directories. Use `docker compose down` to stop the containers. The bind-mounted audit records and trained files remain in the project folder.
