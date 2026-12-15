#!/usr/bin/env python3
"""
🔧 GAVATCORE CONFIG MANAGER
Centralized configuration management
"""

import os
from typing import Any, Dict, Optional
from dotenv import load_dotenv


def _session_path_for_phone(phone: str) -> str:
    digits = ''.join(character for character in phone if character.isdigit())
    return f"sessions/_{digits}.session" if digits else "sessions/asilbaron.session"

class ConfigManager:
    """Centralized configuration manager"""
    
    def __init__(self) -> None:
        # Load environment variables
        load_dotenv()

        asilbaron_phone = os.getenv(
            'ASILBARON_PHONE', os.getenv('GAVATCORE_SYSTEM_PHONE', '')
        )
        asilbaron_session_path = os.getenv(
            'ASILBARON_SESSION_PATH', _session_path_for_phone(asilbaron_phone)
        )
        
        self._config = {
            # Telegram API
            'TELEGRAM_API_ID': os.getenv('TELEGRAM_API_ID'),
            'TELEGRAM_API_HASH': os.getenv('TELEGRAM_API_HASH'),
            
            # Bot phones
            'GAWATBABA_PHONE': os.getenv('GAWATBABA_PHONE', '+905341270212'),
            'BABAGAVAT_PHONE': os.getenv('BABAGAVAT_PHONE', '+905341270212'),
            'YAYINCILARA_PHONE': os.getenv('YAYINCILARA_PHONE', '+15157448533'),
            'XXXGEISHA_PHONE': os.getenv('XXXGEISHA_PHONE', '+19142879542'),
            'ASILBARON_PHONE': asilbaron_phone,
            'ASILBARON_SESSION_PATH': asilbaron_session_path,
            'ASILBARON_EXPECTED_USERNAME': os.getenv(
                'ASILBARON_EXPECTED_USERNAME', 'SiyahKare'
            ),
            'ASILBARON_DM_ENABLED': os.getenv(
                'ASILBARON_DM_ENABLED', 'true'
            ).lower() == 'true',
            'ASILBARON_DM_REQUIRE_OPT_IN': os.getenv(
                'ASILBARON_DM_REQUIRE_OPT_IN', 'false'
            ).lower() == 'true',
            'ASILBARON_HYBRID_MODE': os.getenv(
                'ASILBARON_HYBRID_MODE', 'true'
            ).lower() == 'true',
            
            # OpenAI
            'OPENAI_API_KEY': os.getenv('OPENAI_API_KEY'),
            'OPENAI_MODEL': os.getenv('OPENAI_MODEL', 'gpt-4o'),
            
            # Redis
            'REDIS_URL': os.getenv('REDIS_URL', 'redis://localhost:6379/0'),
            
            # Database
            'POSTGRES_URL': os.getenv('POSTGRES_URL', 'sqlite+aiosqlite:///./data/gavatcore.db'),
            
            # System
            'DEBUG_MODE': os.getenv('DEBUG_MODE', 'false').lower() == 'true',
            'LOG_LEVEL': os.getenv('LOG_LEVEL', 'INFO'),
        }
    
    def get(self, key: str, default: Any = None) -> Any:
        """Get configuration value"""
        return self._config.get(key, default)
    
    def set(self, key: str, value: Any) -> None:
        """Set configuration value"""
        self._config[key] = value
    
    def validate_required(self) -> bool:
        """Validate required configuration"""
        required_keys = [
            'TELEGRAM_API_ID',
            'TELEGRAM_API_HASH',
        ]
        
        for key in required_keys:
            if not self.get(key):
                raise ValueError(f"Required config key missing: {key}")
        
        return True
