"""OS.m3d.pro - autenticação: SRP-6a, TOTP (RFC 6238) e cache cifrado (AES-256-GCM)."""
import base64, hashlib, hmac, os, secrets, struct, time
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

N = int("FFFFFFFFFFFFFFFFC90FDAA22168C234C4C6628B80DC1CD129024E088A67CC74020BBEA63B139B22514A08798E3404DDEF9519B3CD3A431B302B0A6DF25F14374FE1356D6D51C245E485B576625E7EC6F44C42E9A637ED6B0BFF5CB6F406B7EDEE386BFB5A899FA5AE9F24117C4B1FE649286651ECE45B3DC2007CB8A163BF0598DA48361C55D39A69163FA8FD24CF5F83655D23DCA3AD961C62F356208552BB9ED529077096966D670C354E4ABC9804F1746C08CA18217C32905E462E36CE3BE39E772C180E86039B2783A2EC07A28FB5C55DF06F4C52C9DE2BCBF6955817183995497CEA956AE515D2261898FA051015728E5A8AACAA68FFFFFFFFFFFFFFFF", 16); G = 2; L = 256   # grupo MODP 2048 bits (RFC 3526 #14)
def H(*a): return hashlib.sha256(b"".join(a)).digest()
def i2b(x): return x.to_bytes(L, "big")
def b2i(b): return int.from_bytes(b, "big")
K_ = b2i(H(i2b(N), i2b(G)))
def _x(user, pw, salt): return b2i(H(salt, H(f"{user}:{pw}".encode())))
def verifier(user, pw, salt): return pow(G, _x(user, pw, salt), N)
def _proof(user, salt, A, B, K):
    return H(bytes(a ^ b for a, b in zip(H(i2b(N)), H(i2b(G)))), H(user.encode()), salt, i2b(A), i2b(B), K)

class Server:
    def __init__(s, user, salt, v):
        s.user, s.salt, s.v = user, salt, v
        s.b = secrets.randbelow(N - 2) + 1
        s.B = (K_ * v + pow(G, s.b, N)) % N
    def verify(s, A, M1):
        if A % N == 0: return None
        u = b2i(H(i2b(A), i2b(s.B)))
        if u == 0: return None
        K = H(i2b(pow(A * pow(s.v, u, N) % N, s.b, N)))
        if not hmac.compare_digest(_proof(s.user, s.salt, A, s.B, K), M1): return None
        return H(i2b(A), M1, K)

class Client:
    def __init__(s, user, pw):
        s.user, s.pw = user, pw
        s.a = secrets.randbelow(N - 2) + 1; s.A = pow(G, s.a, N)
    def process(s, salt, B):
        if B % N == 0: raise ValueError("B inválido")
        u = b2i(H(i2b(s.A), i2b(B))); x = _x(s.user, s.pw, salt)
        s.K = H(i2b(pow((B - K_ * pow(G, x, N)) % N, s.a + u * x, N)))
        s.M1 = _proof(s.user, salt, s.A, B, s.K); return s.M1
    def verify(s, M2): return hmac.compare_digest(M2, H(i2b(s.A), s.M1, s.K))

def new_secret(): return base64.b32encode(os.urandom(10)).decode()
def totp(secret, t=None, step=30):
    c = int((time.time() if t is None else t) // step)
    h = hmac.new(base64.b32decode(secret), struct.pack(">Q", c), "sha1").digest(); o = h[-1] & 15
    return "%06d" % ((struct.unpack(">I", h[o:o + 4])[0] & 0x7FFFFFFF) % 10**6)
def check_totp(secret, code):
    return any(hmac.compare_digest(totp(secret, time.time() + d * 30), str(code)) for d in (-1, 0, 1))

def _key(pw, salt): return hashlib.scrypt(pw.encode(), salt=salt, n=2**14, r=8, p=1, dklen=32)
def seal(pw, data):
    salt, nonce = os.urandom(16), os.urandom(12)
    return b"M3D1" + salt + nonce + AESGCM(_key(pw, salt)).encrypt(nonce, data, b"m3d-cache-v1")
def unseal(pw, blob):
    if blob[:4] != b"M3D1": raise ValueError("formato inválido")
    return AESGCM(_key(pw, blob[4:20])).decrypt(blob[20:32], blob[32:], b"m3d-cache-v1")
