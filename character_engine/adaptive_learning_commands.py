"""Transport-independent commands; transport must verify sender and direction."""
NOTICE = ("AI eğitimine katılım isteğe bağlıdır. İzin sonrası mesajlardan "
          "maskelenmiş eğitim adayları üretilebilir. Maskeleme tam anonimlik "
          "garantisi vermez. /learn_confirm ile kabul edin. /learn_off ile "
          "izni iptal edip yerel adayları silin. Önceki dışa aktarımlar "
          "ve eğitilmiş modeller otomatik silinmez.")

NOTICE_VERSION = "1"

def handle_learning_command(text, *, scope, subject, incoming, private,
                            consent, operator_enabled=False):
    if not incoming or not private or not subject:
        return None
    command = text.strip().lower()
    with consent.db:
        consent.db.execute("""CREATE TABLE IF NOT EXISTS adaptive_learning_notice (
            tenant TEXT, persona TEXT, subject TEXT, version TEXT,
            shown_at INTEGER NOT NULL, PRIMARY KEY(tenant,persona,subject))""")
    key = (scope.tenant, scope.persona, subject)
    if command == "/learn_off":
        consent.set(scope, subject, False)
        with consent.db:
            consent.db.execute("DELETE FROM adaptive_learning_notice WHERE tenant=? AND persona=? AND subject=?", key)
        return "Eğitim izni kapatıldı; yerel eğitim örnekleri silindi."
    if command == "/learn_status":
        return "Eğitim izni: " + ("açık" if consent.allowed(scope, subject) else "kapalı")
    if command in ("/learn_on", "/learn_confirm"):
        if not operator_enabled:
            return "Eğitim özelliği kapalı."
        if command == "/learn_on":
            with consent.db:
                consent.db.execute("INSERT OR REPLACE INTO adaptive_learning_notice VALUES(?,?,?,?,CAST(strftime('%s','now') AS INTEGER))", (*key, NOTICE_VERSION))
            return NOTICE
        row = consent.db.execute("SELECT version FROM adaptive_learning_notice WHERE tenant=? AND persona=? AND subject=? AND shown_at >= CAST(strftime('%s','now') AS INTEGER)-600", key).fetchone()
        if row is None or row[0] != NOTICE_VERSION:
            return "Önce /learn_on ile eğitim koşullarını okuyun."
        consent.set(scope, subject, True)
        with consent.db:
            consent.db.execute("DELETE FROM adaptive_learning_notice WHERE tenant=? AND persona=? AND subject=?", key)
        return "Eğitim izni açık. /learn_off ile iptal edebilirsiniz."
    return None
