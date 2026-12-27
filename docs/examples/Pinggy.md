# Flaredantic Pinggy Examples 📚

This document provides various examples of how to use Flaredantic with [Pinggy](https://pinggy.io) tunnels in different scenarios.

## Limits

Without an account, Pinggy closes a tunnel after 60 minutes, and shows browsers a warning page first. Requests with the header `X-Pinggy-No-Screen` [don't get that page](https://pinggy.io/docs/http_tunnels/screening/). Both limits are gone with the token of a Pro account.

## Basic Examples

### Simple HTTP Server
```python
from http.server import HTTPServer, SimpleHTTPRequestHandler
from flaredantic import PinggyTunnel, PinggyConfig

# Create a basic HTTP server
server = HTTPServer(('localhost', 8000), SimpleHTTPRequestHandler)

# Create and start tunnel
config = PinggyConfig(port=8000)
with PinggyTunnel(config) as tunnel:
    print(f"Server accessible at: {tunnel.tunnel_url}")
    server.serve_forever()
```

### SSH Server
```python
from flaredantic import PinggyTunnel, PinggyConfig

config = PinggyConfig(port=22, protocol="tcp")
with PinggyTunnel(config) as tunnel:
    host, port = tunnel.tunnel_url.split(":")
    print(f"Connect using: ssh -p {port} your-username@{host}")
    input("Press Enter to stop the tunnel...")
```

The same from the command line:
```bash
flare start 22 --protocol tcp
```

### Encrypted All the Way
With `protocol="tls"` the traffic is only decrypted by the local server, which needs its own certificate. Pinggy passes it on as it is:
```python
from flaredantic import PinggyTunnel, PinggyConfig

config = PinggyConfig(port=8443, protocol="tls")
with PinggyTunnel(config) as tunnel:
    print(f"Server accessible at: https://{tunnel.tunnel_url}")
    input("Press Enter to stop the tunnel...")
```

### Pro Account
```python
import os
from flaredantic import PinggyTunnel, PinggyConfig

config = PinggyConfig(port=8080, token=os.environ["MY_PINGGY_TOKEN"])
with PinggyTunnel(config) as tunnel:
    print(f"Tunnel URL: {tunnel.tunnel_url}")
    input("Press Enter to stop the tunnel...")
```

If `token` is not set, the `PINGGY_TOKEN` environment variable is used, which also works from the CLI:
```bash
PINGGY_TOKEN=... flare start 8080 --provider pinggy
```

## Common Issues and Solutions

### SSH Not Installed
Pinggy tunnels are SSH connections, see [how to install an SSH client](Serveo.md#ssh-not-installed).
