from bot_logic import TutorBot

VK_TOKEN = "vk1.a.RdVQCRoB7mB2XoD_fTsCPyesFpgAqyCmPQ6c0W7Xi0rmZyB5qivOKCVU0sUf_O3TOKtN5bWj6iWioj0f7OCLLavNZCtevqyTACOJfTTL6BnDw1Tp7LIVAenYjZPLkHL33HSCySOasL5EXNXpZHiDQ7Lx4WepjHvMwIju-Pr61s8YjMus88kDG-thtkdvg3yEVt0rTZvQ0LhEihWlVcGZfw"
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