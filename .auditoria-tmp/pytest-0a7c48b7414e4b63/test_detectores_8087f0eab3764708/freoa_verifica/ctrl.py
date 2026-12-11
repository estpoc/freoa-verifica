def solto(conn, cands):
    for c in cands:
        try:
            conn.fetch(c)
        except Exception:
            continue
def le(resp):
    dados = resp.body if resp else None
    parse_x(dados)
    return resp.body.decode('utf-8')
