"""
Code for the fake programs that several tests need, see conftest.py. What they print is
taken from the real ones.
"""

CLOUDFLARED_URL = "https://attorney-burn-assist-suddenly.trycloudflare.com"

CLOUDFLARED_URL_LINES = f"""
say("2026-12-27T00:56:23Z INF Thank you for trying Cloudflare Tunnel. (https://www.cloudflare.com/website-terms/)",
    "2026-12-27T00:56:23Z INF Requesting new quick Tunnel on trycloudflare.com...",
    "2026-12-27T00:56:27Z INF |  Your quick Tunnel has been created! Visit it at (it may take some time to be reachable):  |",
    "2026-12-27T00:56:27Z INF |  {CLOUDFLARED_URL}                                   |",
    'INF Settings: map[ha-connections:1 no-autoupdate:true url:http://localhost:8080]')
"""

CLOUDFLARED_CONNECTED = """
say('2026-12-27T00:56:28Z INF Registered tunnel connection connIndex=0 connection=1 event=0 ip=198.41.192.7 protocol=quic')
"""

CLOUDFLARED = f"""
{CLOUDFLARED_URL_LINES}
time.sleep(0.1)
{CLOUDFLARED_CONNECTED}
run_until_stopped()
"""

# Logs in once the file .login exists. The IDs in the file .taken belong to someone else.
# The real one greets only once, unless it can't remember that.
DEVTUNNEL = """
state_path = os.environ["FAKE_LOG"] + ".devtunnel.json"
taken_path = os.environ["FAKE_LOG"] + ".taken"
taken = open(taken_path).read().split() if os.path.exists(taken_path) else []
state = {"user": False, "tunnels": {}}
if os.path.exists(state_path):
    with open(state_path) as file:
        state = json.load(file)

def done(code=0):
    with open(state_path, "w") as file:
        json.dump(state, file)
    sys.exit(code)

if not state["user"]:
    say("Welcome to dev tunnels!", "CLI version: 1.0.2214+1f0bfebb14", "", "By using the software, you agree to",
        "  - the dev tunnels License Terms: https://aka.ms/devtunnels/tos",
        "  - the Microsoft Privacy Statement: https://privacy.microsoft.com/privacystatement", "",
        "Report issues on GitHub: https://aka.ms/devtunnels/issues",
        "Use 'devtunnel --help' to see available commands or visit: https://aka.ms/devtunnels/docs", "")
if args == ["user", "show"]:
    say("Logged in as octocat using GitHub." if state["user"] else "Not logged in.")
elif args[:2] == ["user", "login"]:
    say("Browse to https://github.com/login/device and enter the code: ABCD-1234")
    while not os.path.exists(os.environ["FAKE_LOG"] + ".login"):
        time.sleep(0.05)
    state["user"] = True
    say("Logged in as octocat using GitHub.")
elif args[0] == "show":
    done(0 if args[1] in state["tunnels"] else 1)
elif args[0] == "create":
    if args[1] in taken:
        say("Tunnel service error: Conflict with existing entity. Retry tunnel operation.")
        done(1)
    state["tunnels"][args[1]] = {}
elif args[0] == "port":
    ports = state["tunnels"][args[2]]
    port = args[args.index("-p") + 1]
    if args[1] == "create":
        ports[port] = args[args.index("--protocol") + 1]
    elif port not in ports:
        say("Tunnel service error: Not found")
        done(1)
    elif args[1] == "delete":
        del ports[port]
    else:
        say(json.dumps({"port": {"portNumber": int(port), "protocol": ports[port]}}, indent=2))
elif args[0] == "host":
    for port in sorted(state["tunnels"][args[1]], key=int):
        say(f"Hosting port: {port}",
            f"Connect via browser: https://abc123.euw.devtunnels.ms:{port}, https://abc123-{port}.euw.devtunnels.ms",
            f"Inspect network activity: https://abc123-{port}-inspect.euw.devtunnels.ms", "")
    say("Ready to accept connections for tunnel: " + args[1])
    run_until_stopped()
done()
"""

# Its socket is a file with its PID
TAILSCALED = """
with open("tailscaled.sock", "w") as socket:
    socket.write(str(os.getpid()))
run_until_stopped()
"""

# Logs in once the file .login exists, and Funnel is enabled once .funnel exists. An admin
# has to approve the machine by creating .approved, if there is a file .approval. With the
# file .exits it doesn't wait until Funnel is enabled, with .forbidden there isn't even a link.
TAILSCALE = """
flags = [arg for arg in args if arg.startswith("--")]
command = [arg for arg in args if not arg.startswith("--")]
files = os.environ["FAKE_LOG"]

def exists(name):
    return os.path.exists(files + name)

if "--socket=tailscaled.sock" in flags:
    try:
        with open("tailscaled.sock") as socket:
            os.kill(int(socket.read()), 0)
    except (OSError, ValueError):
        say("failed to connect to local tailscaled")
        sys.exit(1)
needs_approval = exists(".approval") and not exists(".approved")
if command == ["status"]:
    state = "NeedsLogin" if not exists(".login") else "NeedsMachineAuth" if needs_approval else "Running"
    say(json.dumps({"BackendState": state}))
elif command == ["up"]:
    if any(flag.startswith("--authkey=") for flag in flags):
        open(files + ".login", "w").close()
    if not exists(".login"):
        say("", "To authenticate, visit:", "", "\\thttps://login.tailscale.com/a/abc123", "")
    while not exists(".login"):
        time.sleep(0.05)
    if needs_approval:
        say("", "To approve your machine, visit (as admin):", "", "\\thttps://login.tailscale.com/admin", "")
    while exists(".approval") and not exists(".approved"):
        time.sleep(0.05)
    say("Success.")
elif command[0] == "funnel":
    if exists(".forbidden"):
        say("Funnel is not enabled on your tailnet.", "Only an admin can enable it.")
        sys.exit(0)
    if not exists(".funnel"):
        say("Funnel is not enabled on your tailnet.", "To enable, visit:", "",
            "         https://login.tailscale.com/f/funnel?node=abc", "")
        if exists(".exits"):
            sys.exit(0)
    while not exists(".funnel"):
        time.sleep(0.05)
    say("Available on the internet:", "", "https://flaredantic.tail1234.ts.net/", "|-- proxy " + command[1], "",
        "Press Ctrl+C to exit.")
    run_until_stopped()
elif command[0] == "cert":
    if not exists(".cert"):
        time.sleep(2.5)  # Let's Encrypt
        open(files + ".cert", "w").close()
"""

BORE = """
if os.environ.get("BORE_SECRET") != "s3cret" and "secret.example" in args:
    say("Error: server requires authentication, but no client secret was provided")
    sys.exit(1)
port = args[args.index("--port") + 1] if "--port" in args else 20010
say("\\x1b[2m2026-12-27T00:56:59Z\\x1b[0m \\x1b[32m INFO\\x1b[0m \\x1b[2mbore_cli::client\\x1b[0m: connected to server \\x1b[3mremote_port\\x1b[0m\\x1b[2m=\\x1b[0m" + str(port),
    "\\x1b[2m2026-12-27T00:56:59Z\\x1b[0m \\x1b[32m INFO\\x1b[0m \\x1b[2mbore_cli::client\\x1b[0m: listening at " + args[args.index("--to") + 1] + ":" + str(port))
run_until_stopped()
"""
