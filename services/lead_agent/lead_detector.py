"""Showgirl & Creator Lead Detector Engine.

Analyzes Telegram group messages to accurately detect and qualify adult content creators,
cam models, and show sellers for GavatCore automated bot sales outreach.
"""
from __future__ import annotations

import re
import logging
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Tuple

logger = logging.getLogger("gavatcore.lead_agent.detector")


@dataclass
class DetectionResult:
    is_lead: bool
    confidence_score: int  # 0 to 100
    category: str          # CAM_SHOW, ARCHIVE_MEDIA, VIP_GROUP, CUSTOM_REQUEST, GENERAL
    matched_keywords: List[str] = field(default_factory=list)
    reasons: List[str] = field(default_factory=list)
    lead_type: str = "POTENTIAL"  # HIGH_PRIORITY, QUALIFIED, POTENTIAL, IGNORED


class ShowgirlLeadDetector:
    """Intelligent NLP & pattern matcher to qualify show sellers while eliminating buyers and spammers."""

    # 1. Category-specific keywords
    CAM_KEYWORDS = [
        "görüntülü", "goruntulu", "şov", "sov", "show", "cam açılır", "cam acilir",
        "camdeyim", "seans", "seanslık", "dakikalık", "canlı yayın", "canli yayin",
        "cam show", "özel şov", "ozel sov", "görüntülü var", "görüntülü yapılır",
        "goruntulu yapilir", "show var", "şov var", "açıyorum", "aciyorum"
    ]

    ARCHIVE_KEYWORDS = [
        "arşiv", "arsiv", "video paketi", "foto koleksiyon", "mega arşiv",
        "özel video", "ozel video", "özel foto", "ozel foto", "arşiv satışı",
        "arsiv satisi", "video arşivi", "arsivi", "içerik satışı", "icerik satisi",
        "fotoğraflar", "videolarım", "videolarim", "full albüm", "full album"
    ]

    VIP_KEYWORDS = [
        "vip grup", "vip kanal", "vip abonelik", "ücretli grup", "ucretli grup",
        "özel grup", "ozel grup", "içerik kanalı", "icerik kanali", "özel kanal"
    ]

    CUSTOM_KEYWORDS = [
        "özel istek", "ozel istek", "isme özel", "isme ozel", "fantezi video",
        "istek video", "kişiye özel", "kisiye ozel", "özel kayıt", "ozel kayit"
    ]

    # 2. Commercial / Selling intent markers
    PAYMENT_MARKERS = [
        "iban", "papara", "havale", "eft", "ücretli", "ucretli", "fiyat",
        "tl", "₺", "menü", "menu", "tarife", "dekont", "peşin", "pesin",
        "ön ödeme", "on odeme", "kapora", "fiyat listesi", "kripto", "kripto para"
    ]

    SELLER_INTENT_MARKERS = [
        "dm gel", "dm gelin", "özele gel", "ozele gel", "özelden yaz", "ozelden yaz",
        "yaparım", "yaparim", "açıyorum", "aciyorum", "ilgilenenler yazsın",
        "ilgilenenler dm", "detaylar dm", "fiyatlar dm", "bilgi için dm",
        "isteyen dm", "özeldeyim", "ozeldeyim", "satılık", "satilik", "satıyorum"
    ]

    # 3. Negative keywords (Buyers / Inquirers looking for girls -> DO NOT PITCH BOT TO THEM)
    BUYER_NEGATIVES = [
        "arayan var mı", "arayan var mi", "show yapan var mı", "sov yapan var mi",
        "şov yapan kız", "kız arıyorum", "bayan arıyorum", "ücretli arıyorum",
        "var mı şovcu", "nerdesin", "showcu var mı", "görüntülü yapacak",
        "görüntülü yapan kız", "ücretli kız", "bayan arayan", "fake misin",
        "kaç para", "fiyat ne kadar", "yer var mı", "reel misin", "buluşma var mı",
        "kız aranıyor", "şov arıyorum", "cam açacak var mı"
    ]

    # 4. General Bot/Spam/Crypto negatives
    SPAM_NEGATIVES = [
        "casino", "slot", "sweet bonanza", "bahis", "kripto", "bitcoin",
        "usdt", "deneme bonusu", "freespin", "yatırımsız", "yatirimsiz"
    ]

    def __init__(self, min_confidence_threshold: int = 50) -> None:
        self.min_confidence_threshold = min_confidence_threshold

    def analyze(
        self,
        text: str,
        sender_username: Optional[str] = None,
        sender_first_name: Optional[str] = None,
        has_media: bool = False,
    ) -> DetectionResult:
        """Evaluates message and sender attributes to qualify as a showgirl/seller lead."""
        if not text:
            return DetectionResult(
                is_lead=False,
                confidence_score=0,
                category="NONE",
                reasons=["Boş mesaj metni"],
                lead_type="IGNORED",
            )

        lower_text = text.lower()
        reasons: List[str] = []
        matched_keywords: List[str] = []
        score = 0

        # Check spam negatives first
        for spam_word in self.SPAM_NEGATIVES:
            if spam_word in lower_text:
                return DetectionResult(
                    is_lead=False,
                    confidence_score=0,
                    category="SPAM",
                    reasons=[f"Spam/Bahis/Kripto filtresine takıldı: '{spam_word}'"],
                    lead_type="IGNORED",
                )

        # Check buyer negatives
        buyer_penalty = 0
        for buyer_phrase in self.BUYER_NEGATIVES:
            if buyer_phrase in lower_text:
                buyer_penalty += 35
                reasons.append(f"Müşteri/Alıcı ifadesi tespit edildi: '{buyer_phrase}'")

        # 1. Match Categories
        cam_matches = [w for w in self.CAM_KEYWORDS if w in lower_text]
        archive_matches = [w for w in self.ARCHIVE_KEYWORDS if w in lower_text]
        vip_matches = [w for w in self.VIP_KEYWORDS if w in lower_text]
        custom_matches = [w for w in self.CUSTOM_KEYWORDS if w in lower_text]

        # Determine dominant category
        category_counts = {
            "CAM_SHOW": len(cam_matches),
            "ARCHIVE_MEDIA": len(archive_matches),
            "VIP_GROUP": len(vip_matches),
            "CUSTOM_REQUEST": len(custom_matches),
        }
        dominant_category = max(category_counts, key=category_counts.get)
        dominant_count = category_counts[dominant_category]

        if dominant_count > 0:
            category = dominant_category
            score += min(dominant_count * 15, 35)
            matched = (
                cam_matches if category == "CAM_SHOW"
                else archive_matches if category == "ARCHIVE_MEDIA"
                else vip_matches if category == "VIP_GROUP"
                else custom_matches
            )
            matched_keywords.extend(matched)
            reasons.append(f"Kategori anahtar kelimeleri eşleşti ({category}): {', '.join(matched)}")
        else:
            category = "GENERAL"

        # 2. Commercial / Payment Markers
        payment_matches = [p for p in self.PAYMENT_MARKERS if p in lower_text]
        if payment_matches:
            score += min(len(payment_matches) * 12, 25)
            matched_keywords.extend(payment_matches)
            reasons.append(f"Ödeme/fiyat belirteçleri bulundu: {', '.join(payment_matches)}")

        # 3. Seller Intent Markers (First-person, inviting to DM)
        seller_matches = [s for s in self.SELLER_INTENT_MARKERS if s in lower_text]
        if seller_matches:
            score += min(len(seller_matches) * 12, 25)
            matched_keywords.extend(seller_matches)
            reasons.append(f"Satıcı eylem çağrıları bulundu: {', '.join(seller_matches)}")

        # 4. Media bonus (Showgirls often send preview photos/videos with their caption)
        if has_media:
            score += 10
            reasons.append("Mesaja medya (fotoğraf/video önizleme) eşlik ediyor")

        # 5. Price pattern detection (e.g., '150 tl', '200₺', '300 tl')
        price_patterns = re.findall(r"(\d+)\s*(tl|₺|tl'ye|euro|dolar|stars)", lower_text)
        if price_patterns:
            score += 15
            reasons.append(f"Fiyat kalıbı bulundu: {price_patterns[0][0]} {price_patterns[0][1]}")

        # 6. Sender name clues (female names, emojis, 'official', 'show' in handle)
        sender_clues = []
        name_str = f"{sender_username or ''} {sender_first_name or ''}".lower()
        if any(f in name_str for f in ["show", "şov", "cam", "vip", "özel", "model", "official"]):
            sender_clues.append("İsimde model/şov emaresi")
            score += 10

        if sender_clues:
            reasons.extend(sender_clues)

        # Apply buyer penalties
        score = max(0, score - buyer_penalty)
        score = min(score, 100)

        is_lead = score >= self.min_confidence_threshold and (bool(payment_matches) or bool(seller_matches) or dominant_count >= 2)

        if score >= 75:
            lead_type = "HIGH_PRIORITY"
        elif score >= 55:
            lead_type = "QUALIFIED"
        elif score >= 35:
            lead_type = "POTENTIAL"
        else:
            lead_type = "IGNORED"

        return DetectionResult(
            is_lead=is_lead,
            confidence_score=score,
            category=category,
            matched_keywords=list(set(matched_keywords)),
            reasons=reasons,
            lead_type=lead_type,
        )
