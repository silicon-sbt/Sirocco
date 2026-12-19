import socket, struct, time, threading, random
srv = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
srv.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
srv.bind(("0.0.0.0", 67))
srv.settimeout(2)
got = []
def rx():
    try:
        d, a = srv.recvfrom(4096)
        got.append((len(d), a))
    except Exception as e:
        got.append(("ERR", repr(e)))
th = threading.Thread(target=rx, daemon=True); th.start()
time.sleep(0.2)
s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
s.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
s.sendto(b"BROADCAST-TEST", ("255.255.255.255", 67))
th.join(timeout=2.5)
print("broadcast_self_receive:", got)
