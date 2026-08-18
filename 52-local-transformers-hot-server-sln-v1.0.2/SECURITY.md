# Security

The service binds to `127.0.0.1` by default and is intended for local development only.

The controller is not a network security boundary. Do not expose port 8152 to untrusted networks.

The service owns only its managed model-worker process. Model unload terminates that worker to release DirectML/model memory without killing unrelated Python processes.
