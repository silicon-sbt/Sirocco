import socket, struct, random, time, threading, sys, os
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from dhcp_race import parse_dhcp, build_reply, DISCOVER, OFFER

MAGIC = b"\x63\x82\x53\x63"

def build_discover(xid, mac):
    p = struct.pack("!BBBBIHH", 1, 1, 6, 0, xid, 0, 0) + b"\x00"*4 + b"\x00"*4 + b"\x00"*4 + b"\x00"*4
    p += bytes.fromhex(mac) + b"\x00"*10 + b"\x00"*64 + b"\x00"*128 + MAGIC
    p += bytes([53,1,1]) + b"\xff"
    return p

srv = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
srv.bind(("0.0.0.0", 67))
srv.settimeout(3)

results = []
def listener():
    try:
        data, addr = srv.recvfrom(4096)
        t_recv = time.perf_counter()
        d = parse_dhcp(data)
        mtype = d["opts"][53][0]
        pkt = build_reply(d, OFFER, "192.168.0.240", "192.168.0.105", "192.168.0.1", "223.5.5.5", "255.255.255.0", 60)
        srv.sendto(pkt, ("127.0.0.1", 68))
        t_sent = time.perf_counter()
        results.append(("recv_type", mtype, "xid=%08x" % d["xid"], "mac=" + d["chaddr"], "latency_ms=%.3f" % ((t_sent - t_recv)*1000)))
    except Exception as e:
        results.append(("ERR", repr(e)))

th = threading.Thread(target=listener, daemon=True)
th.start()
time.sleep(0.2)

cli = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
cli.bind(("127.0.0.1", 68))
xid = random.randint(1, 0xffffffff)
pkt = build_discover(xid, "98b6e9abcdef")
t0 = time.perf_counter()
cli.sendto(pkt, ("127.0.0.1", 67))
cli.settimeout(2)
try:
    data, addr = cli.recvfrom(4096)
    rtt = (time.perf_counter() - t0) * 1000
    d = parse_dhcp(data)
    results.append(("CLIENT_GOT_OFFER", "xid=%08x" % d["xid"], "yiaddr=" + d["yiaddr"], "type=" + str(d["opts"][53][0]), "rtt_ms=%.3f" % rtt))
except Exception as e:
    results.append(("CLIENT_NO_OFFER", repr(e)))
th.join(timeout=3)
for r in results:
    print(*r)
