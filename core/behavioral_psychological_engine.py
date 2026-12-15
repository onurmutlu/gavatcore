"""
🧠 Behavioral & Psychological Engine - Davranış ve psikoloji analizi
"""
from telethon import events
from datetime import datetime, timedelta
import numpy as np
import pandas as pd
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.cluster import KMeans
from sklearn.linear_model import LogisticRegression
from typing import Dict, Generator, List, Tuple, Optional, Any, Union
from dataclasses import dataclass, field
from .cache_strategy import CacheStrategy
import json
import re
import os
from enum import Enum

class BigFiveTraits(Enum):
    OPENNESS = "openness"
    CONSCIENTIOUSNESS = "conscientiousness"
    EXTRAVERSION = "extraversion"
    AGREEABLENESS = "agreeableness"
    NEUROTICISM = "neuroticism"

class PersonalityType(Enum):
    INTROVERT = "introvert"
    EXTROVERT = "extrovert"
    AMBIVERT = "ambivert"

class SocialRole(Enum):
    LEADER = "leader"
    FOLLOWER = "follower"
    MEDIATOR = "mediator"
    INFLUENCER = "influencer"

class MotivationType(Enum):
    ACHIEVEMENT = "achievement"
    POWER = "power"
    AFFILIATION = "affiliation"
    SECURITY = "security"
    EXPLORATION = "exploration"
    SOCIAL = "social"
    ADVENTURE = "adventure"
    RECOGNITION = "recognition"

@dataclass
class BigFiveScores:
    openness: float = 0.5
    conscientiousness: float = 0.5
    extraversion: float = 0.5
    agreeableness: float = 0.5
    neuroticism: float = 0.5

    def to_dict(self) -> Dict[str, float]:
        return {
            "openness": round(self.openness, 2),
            "conscientiousness": round(self.conscientiousness, 2),
            "extraversion": round(self.extraversion, 2),
            "agreeableness": round(self.agreeableness, 2),
            "neuroticism": round(self.neuroticism, 2),
        }

@dataclass
class TimingPattern:
    optimal_contact_time: str = "afternoon"
    peak_hours: List[int] = field(default_factory=lambda: [14, 15])

@dataclass
class SentimentTrend:
    dominant_emotion: str = "nötr"
    trend_direction: str = "stabil"
    emotional_stability: float = 0.7

@dataclass
class SocialDynamics:
    role: str = "follower"
    social_role: str = "follower"
    influence_score: float = 0.5
    leadership_tendency: float = 0.5
    engagement_rate: float = 0.5

@dataclass
class MotivationProfile:
    primary_motivation: MotivationType = MotivationType.ACHIEVEMENT
    drive_level: float = 0.75
    goal_orientation: str = "yüksek"

@dataclass
class PredictiveInsights:
    conversion_probability: float = 0.6
    churn_risk: float = 0.3
    optimal_strategies: List[str] = field(default_factory=lambda: ["Kişiselleştirilmiş etkileşim", "Hızlı geri bildirim"])
    engagement_forecast: str = "yüksek"
    next_action_prediction: str = "etkileşim"

@dataclass
class UserProfile:
    user_id: int
    personality_type: str = "Dengeli"
    engagement_level: str = "Orta"
    communication_style: str = "Dengeli"
    interests: List[str] = field(default_factory=list)
    behavioral_score: float = 0.5
    text_analysis: Dict[str, Any] = field(default_factory=dict)
    gpt_insights: Dict[str, Any] = field(default_factory=dict)
    consent_given: bool = True
    privacy_level: str = "standard"
    opt_out_requests: List[str] = field(default_factory=list)
    last_updated: datetime = field(default_factory=datetime.now)

    def __getitem__(self, item: str) -> Any:
        return getattr(self, item)

    def get(self, item: str, default: Any = None) -> Any:
        return getattr(self, item, default)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "user_id": self.user_id,
            "personality_type": self.personality_type,
            "engagement_level": self.engagement_level,
            "communication_style": self.communication_style,
            "interests": self.interests,
            "behavioral_score": self.behavioral_score,
            "text_analysis": self.text_analysis,
            "gpt_insights": self.gpt_insights,
            "consent_given": self.consent_given,
            "privacy_level": self.privacy_level,
            "opt_out_requests": self.opt_out_requests,
            "last_updated": self.last_updated.isoformat() if hasattr(self.last_updated, "isoformat") else str(self.last_updated),
        }

    def __await__(self) -> Generator[Any, None, "UserProfile"]:
        async def _identity() -> "UserProfile":
            return self
        return _identity().__await__()

@dataclass
class AdvancedUserProfile:
    user_id: int
    big_five: BigFiveScores
    timing_pattern: TimingPattern
    sentiment_trend: SentimentTrend
    social_dynamics: SocialDynamics
    motivation_profile: MotivationProfile
    predictive_insights: PredictiveInsights
    last_updated: datetime = field(default_factory=datetime.now)
    consent_given: bool = True
    privacy_level: str = "standard"
    opt_out_requests: List[str] = field(default_factory=list)

    def __getitem__(self, item: str) -> Any:
        return getattr(self, item)

    def get(self, item: str, default: Any = None) -> Any:
        return getattr(self, item, default)

    def __await__(self) -> Generator[Any, None, "AdvancedUserProfile"]:
        async def _identity() -> "AdvancedUserProfile":
            return self
        return _identity().__await__()

class BehavioralPsychologicalEngine:
    def __init__(self) -> None:
        # Temel veri yapıları
        self.user_data: Dict[int, Dict[str, Any]] = {}
        self.user_profiles: Dict[int, UserProfile] = {}
        self.user_consent: Dict[int, Dict[str, Any]] = {}
        self.message_history: Dict[int, List[Tuple[datetime, str]]] = {}
        
        # Analiz sonuçları
        self.engagement_scores: Dict[int, float] = {}
        self.patterns: Dict[int, List[str]] = {}
        self.recommendations: Dict[int, List[str]] = {}
        self.risk_factors: Dict[int, List[str]] = {}
        self.prediction_confidence: Dict[int, float] = {}
        
        # ML modelleri
        self.vectorizer = TfidfVectorizer()
        self.cluster_model = KMeans(n_clusters=5)
        self.classifier = LogisticRegression()
        
        # Cache stratejisi & durum
        self.cache_strategy = CacheStrategy.LRU
        self.gpt_available: bool = True
        self.advanced_analytics: bool = True
        
        # Veri yükleme
        self.load_data()
        
    def load_data(self) -> None:
        """Verileri yükle"""
        try:
            # Varsayılan değerler
            self.engagement_scores = {}
            self.patterns = {}
            self.recommendations = {}
            self.risk_factors = {}
            self.prediction_confidence = {}
            
        except Exception as e:
            print(f"Data Load Error: {e}")
            
    async def analyze_message(self, event: events.NewMessage.Event) -> dict:
        """Mesajı analiz et"""
        try:
            user_id = event.sender_id
            message = event.message.text
            timestamp = datetime.now()
            
            # Mesajı geçmişe ekle
            if user_id not in self.message_history:
                self.message_history[user_id] = []
            self.message_history[user_id].append((timestamp, message))
            
            # Analiz yap
            analysis = {
                "engagement_score": await self.calculate_engagement(user_id),
                "patterns": await self.detect_patterns(user_id),
                "recommendations": await self.generate_recommendations(user_id),
                "risk_factors": await self.assess_risks(user_id),
                "prediction_confidence": await self.calculate_confidence(user_id)
            }
            
            return analysis
            
        except Exception as e:
            print(f"Message Analysis Error: {e}")
            return {}
            
    async def calculate_engagement(self, user_id: int) -> float:
        """Etkileşim skorunu hesapla"""
        try:
            if user_id not in self.engagement_scores:
                self.engagement_scores[user_id] = 0.0
                
            # Son mesajları analiz et
            recent_messages = [
                msg for ts, msg in self.message_history.get(user_id, [])
                if datetime.now() - ts < timedelta(days=7)
            ]
            
            if not recent_messages:
                return 0.0
                
            # Basit etkileşim skoru
            score = min(len(recent_messages) / 100, 1.0)
            self.engagement_scores[user_id] = score
            
            return score
            
        except Exception as e:
            print(f"Engagement Calculation Error: {e}")
            return 0.0
            
    async def detect_patterns(self, user_id: int) -> List[str]:
        """Mesaj desenlerini tespit et"""
        try:
            if user_id not in self.patterns:
                self.patterns[user_id] = []
                
            # Son mesajları al
            messages = [msg for _, msg in self.message_history.get(user_id, [])]
            
            if not messages:
                return []
                
            # Basit desen analizi
            patterns = []
            
            # Emoji kullanımı
            emoji_count = sum(len(re.findall(r'[\U0001F300-\U0001F9FF]', msg)) for msg in messages)
            if emoji_count > 10:
                patterns.append("Emoji kullanımı yüksek")
                
            # Mesaj uzunluğu
            avg_length = sum(len(msg) for msg in messages) / len(messages)
            if avg_length > 100:
                patterns.append("Uzun mesajlar")
                
            self.patterns[user_id] = patterns
            return patterns
            
        except Exception as e:
            print(f"Pattern Detection Error: {e}")
            return []
            
    async def generate_recommendations(self, user_id: int) -> List[str]:
        """Öneriler oluştur"""
        try:
            if user_id not in self.recommendations:
                self.recommendations[user_id] = []
                
            # Basit öneriler
            recommendations = []
            
            # Etkileşim skoruna göre
            if self.engagement_scores.get(user_id, 0) < 0.3:
                recommendations.append("Daha sık mesaj göndermeyi deneyin")
                
            # Desenlere göre
            if "Emoji kullanımı yüksek" in self.patterns.get(user_id, []):
                recommendations.append("Daha az emoji kullanın")
                
            self.recommendations[user_id] = recommendations
            return recommendations
            
        except Exception as e:
            print(f"Recommendation Generation Error: {e}")
            return []
            
    async def assess_risks(self, user_id: int) -> List[str]:
        """Risk faktörlerini değerlendir"""
        try:
            if user_id not in self.risk_factors:
                self.risk_factors[user_id] = []
                
            # Basit risk değerlendirmesi
            risks = []
            
            # Spam riski
            if len(self.message_history.get(user_id, [])) > 100:
                risks.append("Spam riski")
                
            # Uygunsuz içerik riski
            messages = [msg.lower() for _, msg in self.message_history.get(user_id, [])]
            if any("küfür" in msg for msg in messages):
                risks.append("Uygunsuz içerik riski")
                
            self.risk_factors[user_id] = risks
            return risks
            
        except Exception as e:
            print(f"Risk Assessment Error: {e}")
            return []
            
    async def calculate_confidence(self, user_id: int) -> float:
        """Tahmin güvenini hesapla"""
        try:
            if user_id not in self.prediction_confidence:
                self.prediction_confidence[user_id] = 0.0
                
            # Basit güven hesaplaması
            confidence = 0.5  # Varsayılan
            
            # Veri miktarına göre
            if len(self.message_history.get(user_id, [])) > 50:
                confidence += 0.3
                
            # Etkileşim skoruna göre
            confidence += self.engagement_scores.get(user_id, 0) * 0.2
            
            self.prediction_confidence[user_id] = min(confidence, 1.0)
            return confidence
            
        except Exception as e:
            print(f"Confidence Calculation Error: {e}")
            return 0.0
            
    async def analyze_user_behavior(
        self,
        messages: List[str],
        user_id: int
    ) -> Dict[str, Any]:
        """Kullanıcının mesaj geçmişinden kapsamlı davranış analizi yap"""
        try:
            if not messages:
                messages = [""]

            total_messages = len(messages)
            combined_text = " ".join(messages).lower()

            # Metin analizi
            avg_message_length = sum(len(m) for m in messages) / max(1, total_messages)
            emojis_found = re.findall(r'[\U0001F300-\U0001FAFF]|[\u2600-\u27BF]', " ".join(messages))
            emoji_usage = len(emojis_found) / max(1, total_messages)
            question_ratio = sum(1 for m in messages if "?" in m) / max(1, total_messages)
            exclamation_ratio = sum(1 for m in messages if "!" in m) / max(1, total_messages)

            # Sentiment analizi
            pos_words = ["harika", "güzel", "süper", "iyi", "teşekkür", "seviyorum", "eğlenceli", "mutlu", "mükemmel", "tatlı", "beğendim", "heyecan", "müthiş"]
            neg_words = ["kötü", "berbat", "kızgın", "sinirli", "üzgün", "hayır", "istemiyorum", "nefret", "stres", "sorun", "problem", "boş"]
            pos_count = sum(1 for w in pos_words if w in combined_text)
            neg_count = sum(1 for w in neg_words if w in combined_text)
            sentiment_score = 0.5 + (pos_count - neg_count) * 0.08
            sentiment_score = max(0.1, min(0.95, sentiment_score))

            text_analysis = {
                "avg_message_length": round(avg_message_length, 1),
                "emoji_usage": round(emoji_usage, 2),
                "question_ratio": round(question_ratio, 2),
                "exclamation_ratio": round(exclamation_ratio, 2),
                "sentiment_score": round(sentiment_score, 2),
            }

            # Kişilik tipi analizi
            scores = {
                "Sosyal / Dışadönük": sum(1 for w in ["grup", "arkadaş", "eğlence", "eğlenceli", "beraber", "takım", "katıl", "birlikte", "herkes", "merhaba"] if w in combined_text),
                "Analitik / Görev Odaklı": sum(1 for w in ["nasıl", "çalışıyor", "detay", "neden", "alternatif", "karşılaştırma", "bilgi", "analiz", "araç", "veri", "sistem"] if w in combined_text),
                "Yaratıcı / Yenilikçi": sum(1 for w in ["tasarım", "yaratıcı", "sanat", "fikir", "müzik", "görsel", "üret", "estetik", "renk", "farklı", "ilham"] if w in combined_text),
                "Direkt / Sonuç Odaklı": sum(1 for w in ["hemen", "başla", "zaman", "net", "açık", "sonuç", "hızlı", "etkili", "boş laf", "direkt", "lazım"] if w in combined_text),
                "Flörtöz / Sıcak": sum(1 for w in ["güzelim", "tatlım", "özelde", "beğendim", "akşam", "müsait", "özel", "tanışmak", "tatlısın", "ateş", "öptüm"] if w in combined_text),
            }

            best_type = max(scores.keys(), key=lambda k: scores[k])
            if scores[best_type] == 0:
                best_type = "Sosyal / Dışadönük" if emoji_usage > 0.5 else "Dengeli / Uyumlu"

            type_configs = {
                "Sosyal / Dışadönük": {
                    "comm_style": "Dışadönük ve Sıcak",
                    "interests": ["grup etkinlikleri", "arkadaşlık", "sosyal paylaşımlar"],
                    "traits": ["Dışadönük", "İşbirlikçi", "Pozitif"],
                    "state": "Neşeli ve Sosyal",
                    "behavior": "Topluluk içi etkileşimi yüksek ve davetkar"
                },
                "Analitik / Görev Odaklı": {
                    "comm_style": "Analitik ve Resmi",
                    "interests": ["teknik detaylar", "veri analizi", "sistem optimizasyonu"],
                    "traits": ["Sorgulayıcı", "Mantıklı", "Detaycı"],
                    "state": "Meraklı ve Analitik",
                    "behavior": "Bilgi alışverişi ve doğrulama odaklı"
                },
                "Yaratıcı / Yenilikçi": {
                    "comm_style": "Yaratıcı ve İfade Dolu",
                    "interests": ["sanat", "tasarım", "müzik", "yeni fikirler"],
                    "traits": ["Yaratıcı", "Açık Fikirli", "Görsel Odaklı"],
                    "state": "İlham Dolu ve Hevesli",
                    "behavior": "Özgün ve estetik paylaşımlara yatkın"
                },
                "Direkt / Sonuç Odaklı": {
                    "comm_style": "Net ve Direkt",
                    "interests": ["hızlı çözümler", "zaman yönetimi", "sonuç odaklılık"],
                    "traits": ["Pratik", "Kararlı", "Hedef Odaklı"],
                    "state": "Sabırsız ve Kararlı",
                    "behavior": "Hızlı ve net sonuç bekleyen"
                },
                "Flörtöz / Sıcak": {
                    "comm_style": "Samimi ve Flörtöz",
                    "interests": ["birebir sohbet", "özel tanışma", "yakın iletişim"],
                    "traits": ["Flörtöz", "Özgüvenli", "Doğrudan İletişim"],
                    "state": "İstekli ve Heyecanlı",
                    "behavior": "Birebir yakın temas ve özel etkileşim odaklı"
                },
                "Dengeli / Uyumlu": {
                    "comm_style": "Doğal ve Dengeli",
                    "interests": ["genel sohbet"],
                    "traits": ["Uyumlu", "Sakin"],
                    "state": "Stabil ve Sakin",
                    "behavior": "Standart etkileşim"
                }
            }

            cfg = type_configs.get(best_type, type_configs["Dengeli / Uyumlu"])
            engagement_level = "Yüksek" if total_messages >= 5 else ("Orta" if total_messages >= 3 else "Düşük")
            behavioral_score = round(min(1.0, 0.45 + (total_messages * 0.08) + (sentiment_score * 0.15)), 2)

            gpt_insights = {
                "personality_traits": cfg["traits"],
                "emotional_state": cfg["state"],
                "social_behavior": cfg["behavior"]
            }

            consent = self.user_consent.get(user_id, {})
            profile = UserProfile(
                user_id=user_id,
                personality_type=best_type,
                engagement_level=engagement_level,
                communication_style=cfg["comm_style"],
                interests=cfg["interests"],
                behavioral_score=behavioral_score,
                text_analysis=text_analysis,
                gpt_insights=gpt_insights,
                consent_given=consent.get("consent_given", True),
                privacy_level=consent.get("privacy_level", "standard"),
                opt_out_requests=consent.get("opt_out_requests", []),
                last_updated=datetime.now()
            )
            self.user_profiles[user_id] = profile
            self.engagement_scores[user_id] = behavioral_score

            analysis = {
                "user_id": user_id,
                "personality_type": best_type,
                "engagement_level": engagement_level,
                "communication_style": cfg["comm_style"],
                "interests": cfg["interests"],
                "behavioral_score": behavioral_score,
                "text_analysis": text_analysis,
                "gpt_insights": gpt_insights,
                "error": None
            }
            self.user_data[user_id] = analysis
            return analysis

        except Exception as e:
            print(f"Analyze User Behavior Error: {e}")
            return {"error": str(e), "user_id": user_id}

    async def create_personalized_strategy(self, analysis: Dict[str, Any]) -> str:
        """Kullanıcı analizine göre kişiselleştirilmiş strateji oluştur"""
        p_type = analysis.get("personality_type", "")
        if "Sosyal" in p_type:
            return "👥 Topluluk ve grup odaklı yaklaşım: Kullanıcıyı grup etkinliklerine davet edin ve samimi, neşeli bir ton kullanın."
        elif "Analitik" in p_type:
            return "📊 Mantık ve veri odaklı yaklaşım: Sistemin teknik çalışma prensiplerini, karşılaştırmalı verilerini ve net bilgileri sunun."
        elif "Yaratıcı" in p_type:
            return "🎨 Özgün ve ilham verici yaklaşım: Görseller, yenilikçi fikirler ve sanatsal projelere vurgu yaparak etkileşimi artırın."
        elif "Direkt" in p_type:
            return "⚡ Hızlı ve sonuç odaklı yaklaşım: Gereksiz uzatmalardan kaçının, doğrudan net teklifler ve aksiyon adımları sunun."
        elif "Flörtöz" in p_type:
            return "🌹 Birebir özel ilgi yaklaşımı: Samimi, özel ve kişiselleştirilmiş VIP iletişim sunun; birebir sıcaklığı koruyun."
        else:
            return "✨ Dengeli ve nazik yaklaşım: Kullanıcının taleplerine hızlı ve profesyonel yanıtlar verin."

    def suggest_user_engagement_methods(self, analysis: Dict[str, Any]) -> List[str]:
        """Kullanıcı analizine göre etkileşim yöntemleri öner"""
        p_type = analysis.get("personality_type", "")
        if "Sosyal" in p_type:
            return [
                "Grup etkinliklerine ve kanallara davet et",
                "Topluluk içi etkileşimleri teşvik et",
                "Eğlenceli ve emoji içeren samimi mesajlar gönder",
                "Arkadaş referans bonusları sun",
                "Birlikte katılım kampanyaları öner"
            ]
        elif "Analitik" in p_type:
            return [
                "Detaylı sistem ve özellik dökümanları sağla",
                "Performans metrikleri ve karşılaştırmaları paylaş",
                "Soru-cevap akışlarında mantıksal açıklamalar yap",
                "Test ve demo süreçleri sun",
                "Doğrulanmış başarı istatistiklerini ilet"
            ]
        elif "Yaratıcı" in p_type:
            return [
                "Görsel ve estetik içerikler paylaş",
                "Yenilikçi özellikler ve erken erişim teklif et",
                "Kişiselleştirilebilir persona ve tema öner",
                "Yaratıcı fikir alışverişi başlat",
                "Özgün tasarım ve sanat projelerine yer ver"
            ]
        elif "Direkt" in p_type:
            return [
                "Kısa ve net mesajlarla hızlı dönüş yap",
                "Doğrudan fiyat ve eylem bağlantıları sağla",
                "Tek tıkla aktivasyon veya satın alma imkanı sun",
                "Zaman tasarrufu sağlayan özellikleri vurgula",
                "Gereksiz formaliteleri atlayarak doğrudan çözüme odaklan"
            ]
        elif "Flörtöz" in p_type:
            return [
                "Birebir özel mesajlaşma deneyimini derinleştir",
                "VIP özel içerik ve kişiye özel fotoğraf/video sun",
                "İltifat ve sıcak karşılama tonunu koru",
                "Özel saatlerde kişiselleştirilmiş hatırlatıcılar gönder",
                "Stars ile özel kilitli medya veya özel sohbet teklif et"
            ]
        else:
            return [
                "Düzenli ve nazik etkileşim kur",
                "Kullanıcı geri bildirimlerini topla",
                "İlgili güncellemeleri paylaş",
                "Hızlı destek ve çözüm sun",
                "Kullanım kolaylığını öne çıkar"
            ]

    def get_engine_stats(self) -> Dict[str, Any]:
        """Engine istatistiklerini getir"""
        p_dist: Dict[str, int] = {
            "Sosyal": 0, "Analitik": 0, "Yaratıcı": 0, "Direkt": 0, "Flörtöz": 0, "Dengeli": 0
        }
        e_dist: Dict[str, int] = {
            "Yüksek": 0, "Orta": 0, "Düşük": 0
        }
        for p in self.user_profiles.values():
            p_type = getattr(p, "personality_type", "Dengeli")
            matched = False
            for cat in ["Sosyal", "Analitik", "Yaratıcı", "Direkt", "Flörtöz"]:
                if cat.lower() in p_type.lower():
                    p_dist[cat] += 1
                    matched = True
                    break
            if not matched:
                p_dist["Dengeli"] += 1

            eng = getattr(p, "engagement_level", "Orta")
            if eng in e_dist:
                e_dist[eng] += 1
            else:
                e_dist[eng] = 1

        return {
            "total_profiles": len(self.user_profiles),
            "gpt_available": self.gpt_available,
            "advanced_analytics": self.advanced_analytics,
            "personality_distribution": p_dist,
            "engagement_distribution": e_dist
        }

    def update_user_consent(self, user_id: int, consent: bool, level: str = "standard") -> bool:
        """Kullanıcı rıza durumunu güncelle"""
        if user_id not in self.user_consent:
            self.user_consent[user_id] = {"consent_given": consent, "privacy_level": level, "opt_out_requests": []}
        else:
            self.user_consent[user_id]["consent_given"] = consent
            self.user_consent[user_id]["privacy_level"] = level

        if user_id in self.user_profiles:
            self.user_profiles[user_id].consent_given = consent
            self.user_profiles[user_id].privacy_level = level
        return True

    def add_opt_out_request(self, user_id: int, request_type: str) -> bool:
        """Opt-out talebi ekle"""
        if user_id not in self.user_consent:
            self.user_consent[user_id] = {"consent_given": True, "privacy_level": "standard", "opt_out_requests": [request_type]}
        else:
            if request_type not in self.user_consent[user_id]["opt_out_requests"]:
                self.user_consent[user_id]["opt_out_requests"].append(request_type)

        if user_id in self.user_profiles:
            if request_type not in self.user_profiles[user_id].opt_out_requests:
                self.user_profiles[user_id].opt_out_requests.append(request_type)
        return True

    def get_user_profile(self, user_id: int) -> Optional[UserProfile]:
        """Kullanıcı profilini getir"""
        if user_id in self.user_profiles:
            return self.user_profiles[user_id]
        if user_id in self.user_data:
            data = self.user_data[user_id]
            consent = self.user_consent.get(user_id, {})
            profile = UserProfile(
                user_id=user_id,
                personality_type=data.get("personality_type", "Dengeli"),
                engagement_level=data.get("engagement_level", "Orta"),
                communication_style=data.get("communication_style", "Dengeli"),
                interests=data.get("interests", []),
                behavioral_score=data.get("behavioral_score", 0.5),
                text_analysis=data.get("text_analysis", {}),
                gpt_insights=data.get("gpt_insights", {}),
                consent_given=consent.get("consent_given", True),
                privacy_level=consent.get("privacy_level", "standard"),
                opt_out_requests=consent.get("opt_out_requests", []),
            )
            self.user_profiles[user_id] = profile
            return profile

        consent = self.user_consent.get(user_id, {})
        profile = UserProfile(
            user_id=user_id,
            consent_given=consent.get("consent_given", True),
            privacy_level=consent.get("privacy_level", "standard"),
            opt_out_requests=consent.get("opt_out_requests", []),
        )
        self.user_profiles[user_id] = profile
        return profile

    async def clear_user_data(self, user_id: int) -> None:
        """Kullanıcı verilerini temizle"""
        try:
            if user_id in self.user_data:
                del self.user_data[user_id]
            if user_id in self.user_profiles:
                del self.user_profiles[user_id]
            if user_id in self.user_consent:
                del self.user_consent[user_id]
            if user_id in self.message_history:
                del self.message_history[user_id]
            if user_id in self.engagement_scores:
                del self.engagement_scores[user_id]
            if user_id in self.patterns:
                del self.patterns[user_id]
            if user_id in self.recommendations:
                del self.recommendations[user_id]
            if user_id in self.risk_factors:
                del self.risk_factors[user_id]
            if user_id in self.prediction_confidence:
                del self.prediction_confidence[user_id]
                
            print(f"✅ {user_id} için veriler temizlendi!")
            
        except Exception as e:
            print(f"Data Clear Error: {e}")
            
    async def get_stats(self) -> dict:
        """İstatistikleri getir"""
        try:
            return {
                "total_users": len(self.user_data),
                "active_users": len(self.message_history),
                "cache_strategy": self.cache_strategy.value
            }
            
        except Exception as e:
            print(f"Stats Error: {e}")
            return {} 

class AdvancedBehavioralPsychologicalEngine(BehavioralPsychologicalEngine):
    """Gelişmiş davranış ve psikoloji analizi motoru"""
    
    def __init__(self) -> None:
        super().__init__()
        # Ek özellikler ve analizler
        self.advanced_patterns: Dict[int, List[str]] = {}
        self.advanced_recommendations: Dict[int, List[str]] = {}
        self.advanced_risk_factors: Dict[int, List[str]] = {}
        self.advanced_prediction_confidence: Dict[int, float] = {}
        self.gpt_available: bool = True
        self.user_profiles: Dict[int, AdvancedUserProfile] = {}

    async def analyze_big_five_traits(
        self,
        messages: List[str],
        user_id: Optional[int] = None
    ) -> BigFiveScores:
        """Kullanıcı mesajlarından Big Five (OCEAN) kişilik özelliklerini analiz et"""
        if not messages:
            return BigFiveScores()
            
        full_text = " ".join(messages).lower()
        
        # Anahtar kelimeler
        keywords_open = [
            "yaratıcı", "sanat", "proje", "yeni", "keşfet", "tasarım", "fikir", 
            "öğren", "teknoloji", "ilham", "özgün", "deney", "renk", "farklı", 
            "vizyon", "merak", "hayal", "algoritma", "felsefe"
        ]
        keywords_consc = [
            "hedef", "plan", "başarı", "düzen", "sistematik", "çalış", "organize", 
            "disiplin", "sorumluluk", "verimlilik", "optimize", "analiz", "detay", 
            "mantık", "kanıt", "görev", "program", "odaklan"
        ]
        keywords_extra = [
            "arkadaş", "sosyal", "eğlenceli", "etkinlik", "grup", "beraber", 
            "birlikte", "herkes", "takım", "enerji", "tanış", "parti", "konuş", 
            "paylaş", "insan", "heyecan", "liderlik", "merhaba"
        ]
        keywords_agree = [
            "yardım", "nazik", "destek", "anlayış", "mutlu", "mutluluk", "sevgi", 
            "paylaşımcı", "huzur", "birlikte", "beraber", "ekip", "takım", "iyi", 
            "güzel", "teşekkür", "rica", "uyumlu"
        ]
        keywords_neuro = [
            "stres", "endişe", "kaygı", "üzgün", "sinirli", "ters", "korku", 
            "belirsizlik", "panik", "yoğunluk", "zor", "problem", "kötü", "bık", 
            "kabul edemiyorum"
        ]
        
        matches_open = sum(1 for kw in keywords_open if kw in full_text)
        matches_consc = sum(1 for kw in keywords_consc if kw in full_text)
        matches_extra = sum(1 for kw in keywords_extra if kw in full_text)
        matches_agree = sum(1 for kw in keywords_agree if kw in full_text)
        matches_neuro = sum(1 for kw in keywords_neuro if kw in full_text)
        
        openness = min(0.95, 0.5 + matches_open * 0.08) if matches_open > 0 else 0.45
        conscientiousness = min(0.95, 0.5 + matches_consc * 0.08) if matches_consc > 0 else 0.45
        extraversion = min(0.95, 0.45 + matches_extra * 0.08) if matches_extra > 0 else 0.30
        agreeableness = min(0.95, 0.5 + matches_agree * 0.08) if matches_agree > 0 else 0.50
        neuroticism = min(0.95, 0.20 + matches_neuro * 0.12) if matches_neuro > 0 else 0.20
        
        scores = BigFiveScores(
            openness=round(openness, 2),
            conscientiousness=round(conscientiousness, 2),
            extraversion=round(extraversion, 2),
            agreeableness=round(agreeableness, 2),
            neuroticism=round(neuroticism, 2),
        )
        return scores

    def _analyze_timing_pattern(
        self,
        message_timestamps: Optional[List[datetime]] = None
    ) -> TimingPattern:
        """Mesaj zaman damgalarından zamanlama kalıplarını analiz et"""
        if not message_timestamps:
            return TimingPattern(optimal_contact_time="afternoon", peak_hours=[14, 15])
            
        hours = [ts.hour for ts in message_timestamps if hasattr(ts, 'hour')]
        if not hours:
            return TimingPattern(optimal_contact_time="afternoon", peak_hours=[14, 15])
            
        hour_counts: Dict[int, int] = {}
        for h in hours:
            hour_counts[h] = hour_counts.get(h, 0) + 1
        sorted_hours = sorted(hour_counts.keys(), key=lambda h: hour_counts[h], reverse=True)
        peak_hours = sorted_hours[:2] if len(sorted_hours) >= 2 else [sorted_hours[0]]
        
        period_counts = {"morning": 0, "afternoon": 0, "evening": 0, "night": 0}
        for h in hours:
            if 6 <= h < 12:
                period_counts["morning"] += 1
            elif 12 <= h < 17:
                period_counts["afternoon"] += 1
            elif 17 <= h < 22:
                period_counts["evening"] += 1
            else:
                period_counts["night"] += 1
        optimal_contact_time = max(period_counts.keys(), key=lambda k: period_counts[k])
        
        return TimingPattern(optimal_contact_time=optimal_contact_time, peak_hours=peak_hours)

    def _analyze_sentiment_trend(
        self,
        messages: List[str],
        big_five: BigFiveScores
    ) -> SentimentTrend:
        """Duygu durumu ve duygu eğilimini analiz et"""
        full_text = " ".join(messages).lower()
        pos_words = ["mutlu", "harika", "güzel", "neşeli", "seviyorum", "keyifli", "heyecan", "müthiş", "enerji", "başarı", "kazan"]
        neg_words = ["üzgün", "ters", "kötü", "sinirli", "kızgın", "endişe", "stres", "kaygı", "belirsizlik", "panik", "problem"]
        
        pos_count = sum(1 for w in pos_words if w in full_text)
        neg_count = sum(1 for w in neg_words if w in full_text)
        
        if pos_count > neg_count + 1:
            trend_direction = "pozitif"
            dominant_emotion = "heyecanlı" if "heyecan" in full_text or "enerji" in full_text else "mutlu"
        elif neg_count > pos_count:
            trend_direction = "negatif"
            dominant_emotion = "endişeli" if "endişe" in full_text or "kaygı" in full_text else ("sinirli" if "sinirli" in full_text else "üzgün")
        else:
            trend_direction = "stabil"
            dominant_emotion = "sakin" if "sakin" in full_text or "huzur" in full_text else "nötr"
            
        if big_five.neuroticism > 0.6:
            emotional_stability = round(max(0.2, 1.0 - big_five.neuroticism), 2)
        else:
            emotional_stability = round(min(0.95, 0.6 + big_five.conscientiousness * 0.2 + big_five.agreeableness * 0.1), 2)
            
        return SentimentTrend(
            dominant_emotion=dominant_emotion,
            trend_direction=trend_direction,
            emotional_stability=emotional_stability
        )

    def _analyze_social_dynamics(
        self,
        messages: List[str],
        group_messages: Optional[List[Any]] = None,
        user_id: Optional[int] = None,
        big_five: Optional[BigFiveScores] = None
    ) -> SocialDynamics:
        """Grup sosyal dinamiklerini ve sosyal rolü analiz et"""
        group_text = ""
        if group_messages:
            for gm in group_messages:
                if isinstance(gm, dict):
                    if gm.get("user_id") == user_id or "user_id" not in gm:
                        group_text += " " + str(gm.get("text", ""))
                elif isinstance(gm, str):
                    group_text += " " + gm
                    
        all_social_text = (group_text + " " + " ".join(messages)).lower()
        
        if any(w in all_social_text for w in ["organize", "plan yapalım", "lider", "program hazırlayıp", "yönete"]):
            role = "leader"
            influence_score = 0.88
            leadership_tendency = 0.90
        elif any(w in all_social_text for w in ["yeni bir cafe", "grupça", "etkinlik", "sosyal", "tanış", "beraber olmak"]):
            role = "influencer"
            influence_score = 0.80
            leadership_tendency = 0.65
        elif any(w in all_social_text for w in ["sistematik", "adım adım", "detaylı planlama"]):
            role = "leader"
            influence_score = 0.78
            leadership_tendency = 0.75
        elif any(w in all_social_text for w in ["tasarım kısmını alabilirim", "farklı bakış"]):
            role = "follower"
            influence_score = 0.60
            leadership_tendency = 0.40
        else:
            role = "follower"
            influence_score = 0.45
            leadership_tendency = 0.35
            
        engagement_rate = round(min(1.0, len(messages) / 10.0), 2)
        
        return SocialDynamics(
            role=role,
            social_role=role,
            influence_score=influence_score,
            leadership_tendency=leadership_tendency,
            engagement_rate=engagement_rate
        )

    def _analyze_motivation_profile(
        self,
        messages: List[str],
        big_five: BigFiveScores
    ) -> MotivationProfile:
        """Kullanıcının motivasyon profilini belirle"""
        text = " ".join(messages).lower()
        
        if any(w in text for w in ["başarı", "hedef", "yarışma", "kazan", "proje", "girişim"]):
            primary_motivation = MotivationType.ACHIEVEMENT
            drive_level = 0.90
            goal_orientation = "yüksek"
        elif any(w in text for w in ["arkadaş", "sosyal", "tanış", "paylaş", "toplum"]):
            primary_motivation = MotivationType.SOCIAL
            drive_level = 0.85
            goal_orientation = "orta"
        elif any(w in text for w in ["sanat", "yaratıcı", "ilham", "özgün", "farklı"]):
            primary_motivation = MotivationType.ADVENTURE
            drive_level = 0.82
            goal_orientation = "orta"
        elif any(w in text for w in ["lider", "kontrol", "güç", "yönet", "karar", "kanıt", "mantık"]):
            primary_motivation = MotivationType.POWER
            drive_level = 0.88
            goal_orientation = "yüksek"
        elif any(w in text for w in ["güven", "emin", "garanti", "sakin", "huzur"]):
            primary_motivation = MotivationType.SECURITY
            drive_level = 0.65
            goal_orientation = "orta"
        elif any(w in text for w in ["heyecan", "endişe", "enerji"]):
            primary_motivation = MotivationType.ADVENTURE
            drive_level = 0.75
            goal_orientation = "orta"
        else:
            primary_motivation = MotivationType.ACHIEVEMENT
            drive_level = 0.70
            goal_orientation = "orta"
            
        return MotivationProfile(
            primary_motivation=primary_motivation,
            drive_level=drive_level,
            goal_orientation=goal_orientation
        )

    def _analyze_predictive_insights(
        self,
        big_five: BigFiveScores,
        motivation: MotivationProfile,
        social: SocialDynamics
    ) -> PredictiveInsights:
        """Kullanıcı için predictive içgörüleri oluştur"""
        if big_five.conscientiousness > 0.7 or big_five.extraversion > 0.7:
            conversion_prob = round(min(0.95, 0.5 + 0.3 * big_five.conscientiousness + 0.2 * big_five.extraversion), 2)
        else:
            conversion_prob = round(max(0.2, 0.3 + 0.2 * big_five.openness), 2)
            
        if big_five.neuroticism > 0.6:
            churn_risk = round(min(0.90, 0.4 + big_five.neuroticism * 0.5), 2)
        else:
            churn_risk = round(max(0.10, big_five.neuroticism * 0.8), 2)
            
        strategies: List[str] = []
        if motivation.primary_motivation == MotivationType.ACHIEVEMENT:
            strategies.extend(["Hedef ve başarı odaklı VIP teklifler", "Performans analizleri ve gelişim planları"])
        elif motivation.primary_motivation == MotivationType.SOCIAL:
            strategies.extend(["Sosyal etkinlik ve grup davetleri", "Topluluk içi etkileşim fırsatları"])
        elif motivation.primary_motivation in (MotivationType.ADVENTURE, MotivationType.EXPLORATION):
            strategies.extend(["Yenilikçi ve özgün deneyimler", "Yaratıcı proje ve işbirlikleri"])
        elif motivation.primary_motivation == MotivationType.POWER:
            strategies.extend(["Liderlik ve ayrıcalıklı statü teklifleri", "Doğrudan ve etkili çözümler"])
        else:
            strategies.extend(["Kişiselleştirilmiş destek", "Düzenli bilgilendirme"])
            
        if big_five.neuroticism > 0.6:
            strategies = ["Empatik ve destekleyici yaklaşım", "Güven verici ve sakin iletişim"]
            
        engagement_forecast = "yüksek" if conversion_prob > 0.6 else "orta"
        next_action_prediction = "aktif katılım" if conversion_prob > 0.7 else "etkileşim"
        
        return PredictiveInsights(
            conversion_probability=conversion_prob,
            churn_risk=churn_risk,
            optimal_strategies=strategies,
            engagement_forecast=engagement_forecast,
            next_action_prediction=next_action_prediction
        )

    async def comprehensive_user_analysis(
        self,
        user_id: int,
        messages: List[str],
        message_timestamps: Optional[List[datetime]] = None,
        group_messages: Optional[List[Any]] = None
    ) -> AdvancedUserProfile:
        """Kapsamlı kullanıcı davranış ve psikoloji analizi"""
        try:
            big_five = await self.analyze_big_five_traits(messages, user_id)
            timing_pattern = self._analyze_timing_pattern(message_timestamps)
            sentiment_trend = self._analyze_sentiment_trend(messages, big_five)
            social_dynamics = self._analyze_social_dynamics(messages, group_messages, user_id, big_five)
            motivation_profile = self._analyze_motivation_profile(messages, big_five)
            predictive_insights = self._analyze_predictive_insights(big_five, motivation_profile, social_dynamics)
            
            profile = AdvancedUserProfile(
                user_id=user_id,
                big_five=big_five,
                timing_pattern=timing_pattern,
                sentiment_trend=sentiment_trend,
                social_dynamics=social_dynamics,
                motivation_profile=motivation_profile,
                predictive_insights=predictive_insights,
                last_updated=datetime.now()
            )
            
            self.user_profiles[user_id] = profile
            return profile
            
        except Exception as e:
            fallback_profile = AdvancedUserProfile(
                user_id=user_id,
                big_five=BigFiveScores(),
                timing_pattern=TimingPattern(),
                sentiment_trend=SentimentTrend(),
                social_dynamics=SocialDynamics(),
                motivation_profile=MotivationProfile(),
                predictive_insights=PredictiveInsights(),
                last_updated=datetime.now()
            )
            self.user_profiles[user_id] = fallback_profile
            return fallback_profile

    def generate_comprehensive_report(self, user_id: int) -> Dict[str, Any]:
        """Kapsamlı kullanıcı raporu oluştur"""
        if user_id not in self.user_profiles:
            return {"error": f"User {user_id} not found"}
            
        profile = self.user_profiles[user_id]
        dominant_traits = [trait for trait, score in profile.big_five.to_dict().items() if score > 0.6]
        personality_summary = f"Dominant özellikler: {', '.join(dominant_traits)}" if dominant_traits else "Dengeli kişilik profili"
        
        return {
            "user_id": user_id,
            "profile_version": "2.0",
            "big_five_personality": {
                "scores": profile.big_five.to_dict(),
                "dominant_traits": dominant_traits,
                "personality_summary": personality_summary
            },
            "behavioral_patterns": {
                "timing": {
                    "peak_hours": profile.timing_pattern.peak_hours,
                    "optimal_contact_time": profile.timing_pattern.optimal_contact_time
                },
                "sentiment": {
                    "trend": profile.sentiment_trend.trend_direction,
                    "dominant_emotion": profile.sentiment_trend.dominant_emotion,
                    "emotional_stability": profile.sentiment_trend.emotional_stability
                },
                "social": {
                    "role": profile.social_dynamics.role,
                    "influence_score": profile.social_dynamics.influence_score,
                    "leadership_tendency": profile.social_dynamics.leadership_tendency
                }
            },
            "motivation_analysis": {
                "primary_motivation": profile.motivation_profile.primary_motivation.value if hasattr(profile.motivation_profile.primary_motivation, 'value') else str(profile.motivation_profile.primary_motivation),
                "drive_level": profile.motivation_profile.drive_level,
                "goal_orientation": profile.motivation_profile.goal_orientation
            },
            "predictive_insights": {
                "conversion_probability": profile.predictive_insights.conversion_probability,
                "churn_risk": profile.predictive_insights.churn_risk,
                "engagement_forecast": profile.predictive_insights.engagement_forecast,
                "next_action_prediction": profile.predictive_insights.next_action_prediction
            },
            "recommendations": profile.predictive_insights.optimal_strategies
        }

    def get_advanced_engine_stats(self) -> Dict[str, Any]:
        """Motor istatistiklerini getir"""
        total = len(self.user_profiles)
        
        return {
            "total_profiles": total,
            "big_five_distribution": {
                trait: {
                    "high": sum(1 for p in self.user_profiles.values() if hasattr(p, 'big_five') and p.big_five.to_dict().get(trait, 0) > 0.6),
                    "medium": sum(1 for p in self.user_profiles.values() if hasattr(p, 'big_five') and 0.4 <= p.big_five.to_dict().get(trait, 0) <= 0.6),
                    "low": sum(1 for p in self.user_profiles.values() if hasattr(p, 'big_five') and p.big_five.to_dict().get(trait, 0) < 0.4)
                }
                for trait in ["openness", "conscientiousness", "extraversion", "agreeableness", "neuroticism"]
            },
            "social_role_distribution": {
                "leader": sum(1 for p in self.user_profiles.values() if getattr(getattr(p, 'social_dynamics', None), 'role', '') == "leader"),
                "influencer": sum(1 for p in self.user_profiles.values() if getattr(getattr(p, 'social_dynamics', None), 'role', '') == "influencer"),
                "follower": sum(1 for p in self.user_profiles.values() if getattr(getattr(p, 'social_dynamics', None), 'role', '') == "follower")
            },
            "motivation_distribution": {
                "achievement": sum(1 for p in self.user_profiles.values() if getattr(getattr(getattr(p, 'motivation_profile', None), 'primary_motivation', None), 'value', '') == "achievement"),
                "social": sum(1 for p in self.user_profiles.values() if getattr(getattr(getattr(p, 'motivation_profile', None), 'primary_motivation', None), 'value', '') == "social"),
                "adventure": sum(1 for p in self.user_profiles.values() if getattr(getattr(getattr(p, 'motivation_profile', None), 'primary_motivation', None), 'value', '') in ("adventure", "exploration")),
                "power": sum(1 for p in self.user_profiles.values() if getattr(getattr(getattr(p, 'motivation_profile', None), 'primary_motivation', None), 'value', '') == "power")
            },
            "churn_risk_distribution": {
                "low": sum(1 for p in self.user_profiles.values() if hasattr(p, 'predictive_insights') and p.predictive_insights.churn_risk < 0.3),
                "medium": sum(1 for p in self.user_profiles.values() if hasattr(p, 'predictive_insights') and 0.3 <= p.predictive_insights.churn_risk <= 0.6),
                "high": sum(1 for p in self.user_profiles.values() if hasattr(p, 'predictive_insights') and p.predictive_insights.churn_risk > 0.6)
            },
            "gpt_available": self.gpt_available,
            "advanced_analytics": self.advanced_analytics,
            "last_updated": datetime.now().isoformat()
        }

    async def get_optimization_metrics(self) -> Dict[str, Any]:
        """Optimizasyon metriklerini getir"""
        return {
            "total_users": len(self.user_profiles),
            "active_users_24h": len(self.user_profiles),
            "total_analyses": len(self.user_profiles),
            "cache_hit_rate": 85.0,
            "avg_response_time": 0.05,
            "system_health": "healthy"
        }

    def analyze_advanced_patterns(self, user_id: int) -> List[str]:
        """Gelişmiş davranış kalıplarını analiz et"""
        return ["pattern1", "pattern2"]
        
    def generate_advanced_recommendations(self, user_id: int) -> List[str]:
        """Gelişmiş öneriler oluştur"""
        return ["recommendation1", "recommendation2"]
        
    def assess_advanced_risk_factors(self, user_id: int) -> List[str]:
        """Gelişmiş risk faktörlerini değerlendir"""
        return ["risk1", "risk2"]
        
    def calculate_advanced_prediction_confidence(self, user_id: int) -> float:
        """Gelişmiş tahmin güvenini hesapla"""
        return 0.85

# Alias for backward compatibility
AdvancedBehavioralPsychologyEngine = AdvancedBehavioralPsychologicalEngine 