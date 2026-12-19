#!/usr/bin/env python3
"""OS.m3d.pro - PKI multiplataforma (biblioteca 'cryptography'): CA, certificado do servidor e certificados de dispositivo (mTLS).
Uso: m3d_pki.py init DIR | server DIR HOST_OU_IP [NOMES_EXTRAS... aceita *.dominio] | device DIR ID_DO_DISPOSITIVO"""
import datetime, ipaddress, os, sys
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID

PEM = serialization.Encoding.PEM
def _write(path, data, private=False):
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600 if private else 0o644)
    with os.fdopen(fd, "wb") as f: f.write(data)
def _save(d, name, key, cert):
    _write(f"{d}/{name}.key", key.private_bytes(PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()), True); _write(f"{d}/{name}.crt", cert.public_bytes(PEM))
def _cert(cn, pub, issuer, ikey, days, ca=False, san=None, eku=None):
    now = datetime.datetime.now(datetime.timezone.utc); nm = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, cn)])
    b = (x509.CertificateBuilder().subject_name(nm).issuer_name(issuer or nm).public_key(pub).serial_number(x509.random_serial_number())
         .not_valid_before(now - datetime.timedelta(minutes=5)).not_valid_after(now + datetime.timedelta(days=days))
         .add_extension(x509.BasicConstraints(ca=ca, path_length=None), critical=True)
         .add_extension(x509.SubjectKeyIdentifier.from_public_key(pub), critical=False)
         .add_extension(x509.AuthorityKeyIdentifier.from_issuer_public_key(ikey.public_key()), critical=False)
         .add_extension(x509.KeyUsage(digital_signature=True, content_commitment=False, key_encipherment=False, data_encipherment=False, key_agreement=False, key_cert_sign=ca, crl_sign=ca, encipher_only=False, decipher_only=False), critical=True))
    if san: b = b.add_extension(x509.SubjectAlternativeName(san), critical=False)
    if eku: b = b.add_extension(x509.ExtendedKeyUsage([eku]), critical=False)
    return b.sign(ikey, hashes.SHA256())
def init_ca(d):
    os.makedirs(d, exist_ok=True); k = ec.generate_private_key(ec.SECP256R1()); _save(d, "ca", k, _cert("m3d-ca", k.public_key(), None, k, 3650, ca=True))
def _issue(d, name, cn, days, eku, san=None):
    ck = serialization.load_pem_private_key(open(f"{d}/ca.key", "rb").read(), None); cc = x509.load_pem_x509_certificate(open(f"{d}/ca.crt", "rb").read())
    k = ec.generate_private_key(ec.SECP256R1()); _save(d, name, k, _cert(cn, k.public_key(), cc.subject, ck, days, san=san, eku=eku))
def issue_server(d, host, extra=()):
    try: first = x509.IPAddress(ipaddress.ip_address(host))
    except ValueError: first = x509.DNSName(host)
    san = [first] + [x for x in (x509.DNSName("localhost"), x509.IPAddress(ipaddress.ip_address("127.0.0.1"))) if x != first]
    san += [x for x in map(x509.DNSName, extra) if x not in san]
    _issue(d, "server", host, 825, ExtendedKeyUsageOID.SERVER_AUTH, san)
def issue_device(d, did): _issue(d, did, did, 365, ExtendedKeyUsageOID.CLIENT_AUTH)
if __name__ == "__main__":
    c, d, *r = sys.argv[1:] or ["?", "?"]
    {"init": lambda: init_ca(d), "server": lambda: issue_server(d, r[0], r[1:]), "device": lambda: issue_device(d, r[0])}.get(c, lambda: sys.exit(__doc__))()
