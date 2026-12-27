# Flaredantic localhost.run Examples 📚

This document provides various examples of how to use Flaredantic with [localhost.run](https://localhost.run) tunnels in different scenarios.

## Limits

The tunnels are free and need no account, but they are slowed down at busy times, and their URL changes from time to time while they are running.

## Basic Examples

### Simple HTTP Server
```python
from http.server import HTTPServer, SimpleHTTPRequestHandler
from flaredantic import LocalhostRunTunnel, LocalhostRunConfig

# Create a basic HTTP server
server = HTTPServer(('localhost', 8000), SimpleHTTPRequestHandler)

# Create and start tunnel
config = LocalhostRunConfig(port=8000)
with LocalhostRunTunnel(config) as tunnel:
    print(f"Server accessible at: {tunnel.tunnel_url}")
    server.serve_forever()
```

### When the URL Changes
`tunnel.tunnel_url` is always the current URL. To be told about a new one, subscribe to the notifications:
```python
from flaredantic import LocalhostRunTunnel, LocalhostRunConfig, NotifyEvent, notifier

def on_event(event):
    if event.event == NotifyEvent.TUNNEL_URL:
        print(f"Server accessible at: {event.data['url']}")

notifier.subscribe(on_event)

with LocalhostRunTunnel(LocalhostRunConfig(port=8080)):
    input("Press Enter to stop the tunnel...")
```

On the command line, run the same command again to get the current URL:
```bash
flare start 8080 --provider localhost.run
```

## Common Issues and Solutions

### SSH Not Installed
localhost.run tunnels are SSH connections, see [how to install an SSH client](Serveo.md#ssh-not-installed).
