# Flaredantic bore Examples 📚

This document provides various examples of how to use Flaredantic with [bore](https://github.com/ekzhang/bore), an open source tunnel for TCP.

bore forwards the traffic as it is. Unless the service encrypts it, as SSH does, it can be read on the way.

## Basic Examples

### Your Own Server
Run bore on a server with a public address. It listens on port 7835, and opens a public port for every tunnel:
```bash
bore server --secret s3cret
```

Then use it for your tunnels:
```python
from flaredantic import BoreTunnel, BoreConfig

config = BoreConfig(
    port=22,
    server="bore.example.com",
    secret="s3cret",
    remote_port=2222  # Leave it out to get any free port
)
with BoreTunnel(config) as tunnel:
    print(f"SSH server accessible at: {tunnel.tunnel_url}")  # bore.example.com:2222
    input("Press Enter to stop the tunnel...")
```

The same from the command line:
```bash
BORE_SECRET=s3cret flare start 22 --provider bore -o server=bore.example.com -o remote_port=2222
```

### The Public Server
Without a `server`, bore.pub is used. It is free and needs no account, but it is not always up:
```bash
flare start 22 --provider bore
```

## Common Issues and Solutions

### Could Not Connect
If you see `could not connect to bore.pub:7835`, the public server is down or your network blocks that port. Use a server of your own, or [Pinggy](Pinggy.md).
