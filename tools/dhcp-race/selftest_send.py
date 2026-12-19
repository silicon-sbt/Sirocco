import socket, struct, time, random
MAGIC=b"\x63\x82\x53\x63"
def build(xid, mac):
    p=struct.pack("!BBBBIHH",1,1,6,0,xid,0,0)+b"\x00"*4+b"\x00"*4+b"\x00"*4+b"\x00"*4+bytes.fromhex(mac)+b"\x00"*10+b"\x00"*64+b"\x00"*128+MAGIC
    p+=bytes([53,1,1])+b"\xff"
    return p
s=socket.socket(socket.AF_INET,socket.SOCK_DGRAM)
s.setsockopt(socket.SOL_SOCKET,socket.SO_BROADCAST,1)
xid=random.randint(1,0xffffffff)
pkt=build(xid,"98b6e9abcdef")
for i in range(2):
    s.sendto(pkt,("255.255.255.255",67))
    print("SENT DISCOVER xid=%08x fake_mac=98b6e9abcdef" % xid)
    time.sleep(0.7)
