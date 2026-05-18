from bot_logic import TutorBot

VK_TOKEN = "vk1.a.7wF3AwiNFtQhm_sjpn4GW67B7xpjQ7TksNmCleKgp-b8IeJhBtmw45X3smqbeJCFwDqjHGzdkDsgULdGIjBLR5qj2j-qp31gt1wKoxxhfW3--VMV6tzoBxR75vgxcr6k2fDDaYIZL58ZW9PMHcA0edW5XCI7RUC7D3xz9lzLTnaSInebDaYZTH9rP2mFJ3lUGDvWcGPPeQnNbFrfNGLWZA"
AI_TOKEN = "sk-or-vv-cd83b5736c548f458af4a5095e33f6cc9c2985f096e130805883bd694be2a66f"
BASE_URL = "https://api.vsegpt.ru/v1"

# Ключи от Supabase (из Settings -> API)
DB_URL = "https://plaaixtzapkeywissatz.supabase.co"
DB_KEY = "sb_secret_OqRGWHWd_V4mU7TZP7DxuQ_IsyCieqi"

if __name__ == "__main__":
    print("Инициализация системы...")
    # Создание бота и передача ему всех ключей
    bot = TutorBot(VK_TOKEN, AI_TOKEN, BASE_URL, DB_URL, DB_KEY)
    
    bot.run()