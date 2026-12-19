from scapy.all import Ether, IP, TCP, UDP, Raw
f = Ether(src="10:ff:e0:05:09:72", dst="e8:a0:cd:d5:56:9b")/IP(src="203.0.113.5", dst="192.168.0.240")/TCP(sport=443, dport=5555, seq=1000, ack=2001, flags=0x12)
b = bytes(f)
print("frame_len", len(b), "ethertype_ok", b[12:14] == b"\x08\x00", "ip_total_len", int.from_bytes(b[16:18],"big"))
d = Ether(src="10:ff:e0:05:09:72", dst="e8:a0:cd:d5:56:9b")/IP(src="192.168.0.106", dst="192.168.0.240")/UDP(sport=53, dport=5555)/Raw(load=b"x"*20)
print("udp_len", len(bytes(d)))
print("OK")
