import threading, time, sys
from scapy.all import Ether, IP, ICMP, sniff, sendp, conf

IFACE = "以太网"
PC_MAC = "10:ff:e0:05:09:72"
PC_IP = "192.168.0.106"
GW_IP = "192.168.0.1"
GW_MAC = "bc:54:fc:47:94:6f"

print("ifaces:", [i.name for i in conf.ifaces.values()][:12], flush=True)

seen = []
def cap():
    try:
        pkts = sniff(iface=IFACE, filter="icmp", timeout=6, count=20)
        for p in pkts:
            seen.append((p[Ether].src, p[Ether].dst, p[IP].src, p[IP].dst, p[ICMP].type))
    except Exception as e:
        seen.append(("SNIFF_ERR", repr(e)))

# 1) 普通 ping 网关，验证抓包
t = threading.Thread(target=cap, daemon=True); t.start()
time.sleep(0.8)
p = Ether(dst=GW_MAC, src=PC_MAC)/IP(src=PC_IP, dst=GW_IP)/ICMP(type=8, id=0x4321, seq=1)/b"captest"
try:
    sendp(p, iface=IFACE, verbose=False)
    print("SENDP_OK capture-test", flush=True)
except Exception as e:
    print("SENDP_ERR", repr(e), flush=True)
t.join(timeout=7)
print("CAPTURED", seen[:8], flush=True)

# 2) 用 L2 注入一个 ICMP 请求给网关，看能否收到回复（验证 scapy 构造/校验和/注入全链路）
seen2 = []
def cap2():
    try:
        pkts = sniff(iface=IFACE, filter="icmp and ether src " + GW_MAC, timeout=5, count=10)
        for p in pkts:
            seen2.append((p[IP].src, p[IP].dst, p[ICMP].type, p[ICMP].id))
    except Exception as e:
        seen2.append(("ERR", repr(e)))
t2 = threading.Thread(target=cap2, daemon=True); t2.start()
time.sleep(0.8)
p2 = Ether(dst=GW_MAC, src=PC_MAC)/IP(src=PC_IP, dst=GW_IP)/ICMP(type=8, id=0x7777, seq=9)/b"injtest"
try:
    sendp(p2, iface=IFACE, verbose=False)
    print("SENDP_OK inject-test", flush=True)
except Exception as e:
    print("SENDP_ERR", repr(e), flush=True)
t2.join(timeout=6)
print("REPLIES", seen2[:8], flush=True)
