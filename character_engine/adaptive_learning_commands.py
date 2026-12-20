"""Transport-independent commands; transport must verify sender and direction."""
NOTICE = ("AI eğitimine katılım isteğe bağlıdır. İzin sonrası mesajlardan "
          "maskelenmiş eğitim adayları üretilebilir. Maskeleme tam anonimlik "
          "garantisi vermez. /learn_confirm ile kabul edin. /learn_off ile "
          "izni iptal edip yerel adayları silin. Önceki dışa aktarımlar "
          "ve eğitilmiş modeller otomatik silinmez.")

def handle_learning_command(text, *, scope, subject, incoming, private,
                            consent, operator_enabled=False):
    if not incoming or not private or not subject:
        return None
    command = text.strip().lower()
    if command == "/learn_off":
        consent.set(scope, subject, False)
        return "Eğitim izni kapatıldı; yerel eğitim örnekleri silindi."
    if command == "/learn_status":
        return "Eğitim izni: " + ("açık" if consent.allowed(scope, subject) else "kapalı")
    if command in ("/learn_on", "/learn_confirm"):
        if not operator_enabled:
            return "Eğitim özelliği kapalı."
        if command == "/learn_on":
            return NOTICE
        consent.set(scope, subject, True)
        return "Eğitim izni açık. /learn_off ile iptal edebilirsiniz."
    return None
