
import socket, threading
LISTEN = ("0.0.0.0", 26080)
TARGET = ("192.168.16.3", 6080)
def pipe(a, b):
    try:
        while True:
            d = a.recv(65536)
            if not d:
                break
            b.sendall(d)
    except Exception:
        pass
    finally:
        for x in (a, b):
            try: x.close()
            except Exception: pass
s = socket.socket()
s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
s.bind(LISTEN)
s.listen(50)
while True:
    c, _ = s.accept()
    try:
        t = socket.create_connection(TARGET)
    except Exception:
        c.close(); continue
    threading.Thread(target=pipe, args=(c, t), daemon=True).start()
    threading.Thread(target=pipe, args=(t, c), daemon=True).start()
