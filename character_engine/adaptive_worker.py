"""Worker-specific scope; never assume SaaS IDs match Telegram tenant IDs."""
import sqlite3
from pathlib import Path
from .adaptive_persona import Scope, RuleStore, compile_context

def worker_scope(tenant_id: int, bot_id: int) -> Scope:
    if type(tenant_id) is not int or type(bot_id) is not int or min(tenant_id, bot_id) <= 0:
        raise ValueError("Invalid worker identity")
    return Scope(f"telegram:{tenant_id}", str(bot_id))

def worker_instructions(path: str, tenant_id: int, bot_id: int, base: str) -> str:
    if not Path(path).is_absolute():
        raise ValueError("Adaptive database path must be absolute")
    db = sqlite3.connect(path, timeout=5)
    try:
        rules = RuleStore(db).approved(worker_scope(tenant_id, bot_id))
        system, _ = compile_context(base, rules, [])
        return system
    finally:
        db.close()

def worker_learning_command(path, tenant_id, bot_id, subject, text, enabled=False, delivered=False):
    from .adaptive_consent import TrainingConsent
    from .adaptive_external_consent import ExternalConsent
    from .adaptive_learning_commands import NOTICE
    from contextlib import closing
    if not Path(path).is_absolute():
        raise ValueError("Adaptive database path must be absolute")
    if type(subject) is not int or subject <= 0:
        return None
    scope = worker_scope(tenant_id,bot_id)
    subject = str(subject)
    key = (scope.tenant,scope.persona,subject)
    with closing(sqlite3.connect(path,timeout=5)) as db:
        training, external = TrainingConsent(db), ExternalConsent(db)
        with db:
            db.execute("""CREATE TABLE IF NOT EXISTS adaptive_delivered_notice (
                tenant TEXT, persona TEXT, subject TEXT, kind TEXT, shown INTEGER,
                PRIMARY KEY(tenant,persona,subject,kind))""")
        kind = "openai" if text.startswith("/learn_openai") else "training"
        if text in ("/learn_off","/learn_openai_off"):
            external.set(scope,subject,False)
            if kind == "training":
                training.set(scope,subject,False)
            with db:
                db.execute("DELETE FROM adaptive_delivered_notice WHERE tenant=? AND persona=? AND subject=?",key)
            return "İzin iptal edildi."
        if text == "/learn_status":
            return f"Eğitim: {training.allowed(scope,subject)}; OpenAI: {external.allowed(scope,subject)}"
        if not enabled:
            return "Eğitim özelliği kapalı."
        if text in ("/learn_on","/learn_openai_on"):
            if delivered:
                with db:
                    db.execute("INSERT OR REPLACE INTO adaptive_delivered_notice VALUES(?,?,?,?,CAST(strftime('%s','now') AS INTEGER))",(*key,kind))
                return None
            with db:
                db.execute("DELETE FROM adaptive_delivered_notice WHERE tenant=? AND persona=? AND subject=? AND kind=?",(*key,kind))
            return NOTICE if kind=="training" else "Maskelenmiş örnekler OpenAI hizmetine gönderilebilir; maskeleme anonimlik garantisi değildir. Sağlayıcı veriyi saklayabilir. Kabul: /learn_openai_confirm. İptal: /learn_openai_off."
        if text in ("/learn_confirm","/learn_openai_confirm"):
            with db:
                cur=db.execute("DELETE FROM adaptive_delivered_notice WHERE tenant=? AND persona=? AND subject=? AND kind=? AND shown>=CAST(strftime('%s','now') AS INTEGER)-600",(*key,kind))
            if cur.rowcount != 1:
                return "Önce ilgili izin koşullarını okuyun."
            if kind=="openai":
                if not training.allowed(scope,subject):
                    return "Önce eğitim izni gerekli."
                external.set(scope,subject,True)
            else:
                training.set(scope,subject,True)
            return "İzin kaydedildi."
        return None
