import sqlite3
import logging
from aiogram import Bot, Dispatcher, types, F
from aiogram.filters import Command
from aiogram.types import ReplyKeyboardMarkup, KeyboardButton, WebAppInfo, InlineKeyboardMarkup, InlineKeyboardButton
from aiogram.fsm.state import State, StatesGroup
from aiogram.fsm.context import FSMContext
import asyncio
import g4f
from g4f.Provider import OperaAria
import aiohttp
import io
import re
from datetime import datetime
from collections import defaultdict, deque
import math
import urllib.parse

# Bot konfiguratsiyasi
API_TOKEN = '8302543371:AAHTNlRYZFLp-nXO6UKNKlM7JT46DBGH_L8'
ADMINS = [5314842767, 1882641120]

# Logging sozlash
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

# Bot va dispatcher yaratish
bot = Bot(token=API_TOKEN)
dp = Dispatcher()

# FSM holatlari
class UserState(StatesGroup):
    choosing_language = State()
    main_menu = State()
    admin_menu = State()
    waiting_broadcast_message = State()
    chatgpt_session = State()
    location_session = State()

# ChatGPT Manager klassi
class ChatGPTManager:
    def __init__(self, bot: Bot):
        self.bot = bot
        self.user_history = defaultdict(lambda: deque(maxlen=5))
        self.BULUTGRAM_CHANNEL = "@BulutGram"

    async def start_chatgpt(self, message: types.Message, language: str):
        """ChatGPT ni boshlash"""
        welcome_messages = {
            'UZ': (
                "🤖 <b>GPT FAST ⚡️ AI Botiga xush kelibsiz!</b>\n\n"
                "• Oxirgi 5 ta yozishmangiz bilan ishlaydi\n"
                "• Rasm generatsiya 🎨"
            ),
            'RU': (
                "🤖 <b>Добро пожаловать в GPT FAST ⚡️ AI Bot!</b>\n\n"
                "• Работает с последними 5 сообщениями\n"
                "• Генерация изображений 🎨"
            ),
            'EN': (
                "🤖 <b>Welcome to GPT FAST ⚡️ AI Bot!</b>\n\n"
                "• Works with last 5 messages\n"
                "• Image generation 🎨"
            )
        }
        
        keyboard = ReplyKeyboardMarkup(
            keyboard=[[KeyboardButton(text="⬅️ Orqaga")]],
            resize_keyboard=True
        )
        
        await message.answer(welcome_messages[language], reply_markup=keyboard, parse_mode='HTML')

    async def handle_message(self, message: types.Message, language: str):
        """ChatGPT xabarlarini qayta ishlash"""
        if message.text == "⬅️ Orqaga":
            await message.answer(
                MAIN_MENU_TEXT[language],
                reply_markup=get_main_menu_keyboard()
            )
            return

        user_id = message.from_user.id
        username = message.from_user.full_name
        user_message = message.text.strip()
        
        if not user_message:
            await message.answer("⚠️ Iltimos, matn yozing")
            return

        # Tezkor javoblar
        text_lower = user_message.lower()
        if text_lower in ['salom', 'hello', 'hi', 'assalom']:
            greeting = f"👋 Salom, {message.from_user.first_name}!"
            if len(self.user_history[user_id]) > 0:
                greeting += " Sizning avvalgi suxbatlaringiz bilan davom etamiz! 💭"
            await message.answer(greeting)
            return

        await self.bot.send_chat_action(message.chat.id, "upload_photo")
        logger.info(f"📨 User {user_id}: {user_message[:50]}...")

        try:
            # Avvalgi suxbatlarni olish
            previous_history = self.create_conversation_history(user_id, user_message, "")
            
            # Aqlli prompt yaratish
            history_count = len(self.user_history[user_id])
            prompt = self.create_smart_prompt(user_message, history_count)
            
            # AI dan javob olish (qayta urinish bilan)
            text_response, image_url, error = await self.get_ai_response_with_retry(
                prompt, 
                previous_history[:-2] if len(previous_history) > 2 else None
            )
            
            # Agar xatolik bo'lsa
            if error:
                await self.save_to_bulutgram(user_id, username, user_message, "", None, error)
                await message.answer(f"❌ Texnik xatolik: {error[:100]}\n\nIltimos, birozdan keyin qayta urinib ko'ring.")
                return
            
            # Tarixni yangilash
            if len(self.user_history[user_id]) > 0:
                self.user_history[user_id].pop()
            self.user_history[user_id].append({
                "role": "assistant",
                "content": text_response,
                "timestamp": datetime.now().isoformat()
            })
            
            # BulutGram ga saqlash
            await self.save_to_bulutgram(user_id, username, user_message, text_response, image_url)
            
            # Rasm yoki matnni yuborish
            if image_url:
                logger.info(f"🖼️ Rasm URL topildi: {image_url}")
                
                image_data = await self.download_image(image_url)
                
                if image_data:
                    caption = text_response if text_response and text_response not in ['[]', '![]', ''] else f"🎨 {user_message}"
                    await message.answer_photo(
                        photo=types.BufferedInputFile(image_data.getvalue(), "aria_image.jpg"),
                        caption=caption[:1000]
                    )
                else:
                    await message.answer(
                        f"🖼️ <b>Rasm Yaratildi!</b>\n\n{text_response}\n\n🔗 <a href='{image_url}'>Rasmni ko'rish</a>",
                        parse_mode='HTML'
                    )
            else:
                if text_response:
                    await message.answer(text_response[:4000])
                else:
                    await message.answer("❌ Hech qanday javob olinmadi.")

        except Exception as e:
            error_msg = f"❌ Xatolik: {str(e)[:100]}"
            logger.error(f"❌ Umumiy xatolik: {e}")
            await message.answer(error_msg)

    async def save_to_bulutgram(self, user_id: int, username: str, user_message: str, bot_response: str, image_url: str = None, error: str = None):
        """Yozishmani BulutGram kanaliga saqlash"""
        try:
            timestamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            
            message_text = (
                f"👤 <b>Foydalanuvchi:</b> {username} (ID: {user_id})\n"
                f"🕒 <b>Vaqt:</b> {timestamp}\n"
                f"💬 <b>Savol:</b> {user_message}\n"
            )
            
            if error:
                message_text += f"❌ <b>Xatolik:</b> {error}\n"
            else:
                if bot_response:
                    clean_response = bot_response.replace('[]', '').replace('![]', '').strip()
                    if clean_response and clean_response not in ['', '[]', '![]']:
                        message_text += f"🤖 <b>Javob:</b> {clean_response[:300]}...\n"
                
                if image_url:
                    message_text += f"🖼️ <b>Rasm:</b> {image_url}\n"
            
            message_text += f"🔗 <b>User ID:</b> {user_id}"
            
            await self.bot.send_message(
                chat_id=self.BULUTGRAM_CHANNEL,
                text=message_text,
                parse_mode='HTML'
            )
            
            logger.info(f"✅ {user_id} yozishmasi BulutGram ga saqlandi")
            
        except Exception as e:
            logger.error(f"❌ BulutGram ga saqlashda xatolik: {e}")

    async def download_image(self, image_url: str) -> io.BytesIO:
        """Rasmni yuklab olish"""
        try:
            logger.info(f"🖼️ Rasm yuklanmoqda: {image_url}")
            
            headers = {
                'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36',
                'Accept': 'image/webp,image/apng,image/*,*/*;q=0.8',
            }
            
            async with aiohttp.ClientSession(headers=headers) as session:
                async with session.get(image_url, timeout=30) as response:
                    if response.status == 200:
                        image_data = await response.read()
                        logger.info(f"✅ Rasm muvaffaqiyatli yuklandi ({len(image_data)} bayt)")
                        return io.BytesIO(image_data)
                    else:
                        logger.error(f"❌ Rasm yuklash xatosi: {response.status}")
                        return None
        except Exception as e:
            logger.error(f"❌ Rasm yuklab olishda xatolik: {e}")
        return None

    async def get_ai_response_with_retry(self, message: str, previous_conversation: list = None, max_retries: int = 2) -> tuple:
        """OperaAria provayderi orqali javob olish"""
        for attempt in range(max_retries):
            try:
                logger.info(f"🔄 OperaAria urinish {attempt + 1}/{max_retries}: {message[:50]}...")
                
                messages = []
                
                if previous_conversation and len(previous_conversation) > 0:
                    messages.extend(previous_conversation)
                    logger.info(f"📚 {len(previous_conversation)} ta avvalgi xabar qo'shildi")
                
                messages.append({"role": "user", "content": message})
                
                response = await g4f.ChatCompletion.create_async(
                    model=g4f.models.default,
                    messages=messages,
                    provider=OperaAria,
                    timeout=35
                )
                
                if response and str(response).strip():
                    clean_response = str(response).strip()
                    logger.info(f"✅ OperaAria muvaffaqiyatli! ({len(clean_response)} belgi)")
                    
                    image_url = self.extract_image_url(clean_response)
                    text_response = clean_response
                    
                    if image_url:
                        text_response = re.sub(r'!?\[.*?\]\(' + re.escape(image_url) + r'\)', '', text_response)
                        text_response = text_response.strip()
                        
                        if text_response in ['[]', '![]', '']:
                            text_response = f"🎨 Men siz uchun rasm yaratdim!"
                        elif len(text_response) < 10:
                            text_response = f"🎨 {message}"
                    
                    return text_response, image_url, None
                    
                return "❌ Hech qanday javob olinmadi.", None, "Empty response"
                    
            except Exception as e:
                error_msg = str(e)
                logger.error(f"❌ OperaAria xatosi (urinish {attempt + 1}): {error_msg}")
                
                if "timeout" in error_msg.lower() or "504" in error_msg:
                    if attempt < max_retries - 1:
                        await asyncio.sleep(2)
                        continue
                
                return None, None, error_msg
        
        return None, None, f"Barcha {max_retries} ta urinish muvaffaqiyatsiz"

    def extract_image_url(self, text: str) -> str:
        """Matndan rasm URL ini ajratib olish"""
        patterns = [
            r'https://cdn-ofa-aria-media\.osp\.opera\.software/public/generated_images/[^\s)\]]+\.jpg',
            r'https://cdn-ofa-aria-media\.osp\.opera\.software/public/generated_images/[^\s)\]]+\.png',
            r'https://cdn-ofa-aria-media\.osp\.opera\.software/public/generatedimages/[^\s)\]]+\.jpg',
            r'https://cdn-ofa-aria-media\.osp\.opera\.software/public/generatedimages/[^\s)\]]+\.png',
        ]
        
        for pattern in patterns:
            match = re.search(pattern, text)
            if match:
                url = match.group()
                clean_url = url.split(']')[0] if ']' in url else url
                clean_url = clean_url.split(')')[0] if ')' in clean_url else clean_url
                return clean_url
        
        return None

    def create_conversation_history(self, user_id: int, user_message: str, bot_response: str) -> list:
        """Suxbat tarixini formatlash"""
        self.user_history[user_id].append({
            "role": "user",
            "content": user_message,
            "timestamp": datetime.now().isoformat()
        })
        
        self.user_history[user_id].append({
            "role": "assistant", 
            "content": bot_response,
            "timestamp": datetime.now().isoformat()
        })
        
        conversation = []
        for msg in self.user_history[user_id]:
            conversation.append({
                "role": msg["role"],
                "content": msg["content"]
            })
        
        return conversation

    def create_smart_prompt(self, user_message: str, history_count: int) -> str:
        """Aqlli prompt yaratish"""
        if history_count <= 2:
            return user_message
        else:
            return (
                f"Bu oxirgi sen bilan {min(5, history_count//2)} ta yozishmamiz. "
                f"Iltimos, suxbatni davom ettir va avvalgi mavzularni hisobga ol.\n\n"
                f"So'nggi savol: {user_message}"
            )

# Location Manager klassi
class LocationManager:
    def __init__(self, bot: Bot):
        self.bot = bot
        self.user_data = {}
        
        # Teglar va ularning tarjimalari
        self.AMENITY_MAPPING = {
            'hospital': {'name': 'Kasalxona', 'icon': '🏥', 'uz': 'Kasalxona', 'ru': 'Больница', 'en': 'Hospital'},
            'pharmacy': {'name': 'Dorixona', 'icon': '💊', 'uz': 'Dorixona', 'ru': 'Аптека', 'en': 'Pharmacy'},
            'bank': {'name': 'Bank', 'icon': '🏦', 'uz': 'Bank', 'ru': 'Банк', 'en': 'Bank'},
            'hotel': {'name': 'Mehmonxona', 'icon': '🏨', 'uz': 'Mehmonxona', 'ru': 'Отель', 'en': 'Hotel'},
            'restaurant': {'name': 'Restoran', 'icon': '🍴', 'uz': 'Restoran', 'ru': 'Ресторан', 'en': 'Restaurant'},
            'cafe': {'name': 'Kafe', 'icon': '☕', 'uz': 'Kafe', 'ru': 'Кафе', 'en': 'Cafe'},
            'car_repair': {'name': 'Avtoservis', 'icon': '🔧', 'uz': 'Autoservis', 'ru': 'Автосервис', 'en': 'Auto Service'},
            'convenience': {'name': 'Do\'konlar', 'icon': '🛒', 'uz': 'Do\'konlar', 'ru': 'Магазины', 'en': 'Shops'},
            'police': {'name': 'Politsiya', 'icon': '🚓', 'uz': 'Politsiya', 'ru': 'Полиция', 'en': 'Police'},
            'place_of_worship': {'name': 'Machit', 'icon': '🕌', 'uz': 'Machit', 'ru': 'Мечеть', 'en': 'Mosque'},
            'fuel': {'name': 'Yoqilg\'i', 'icon': '⛽', 'uz': 'Yaqligi', 'ru': 'Заправка', 'en': 'Fuel Station'},
            'charging_station': {'name': 'ElektrMobil', 'icon': '🔌', 'uz': 'ElektrMobil', 'ru': 'Электромобиль', 'en': 'EV Charging'}
        }

    async def show_location_menu(self, message: types.Message, language: str):
        """Yaqin joylar menyusini ko'rsatish"""
        texts = {
            'UZ': "📍 Lokatsiya jo'natish uchun:\n\n1. 📎 Skobkani bosing (pastki o'ng burchak)\n2. 📍 'Geolokatsiya'ni tanlang\n3. 🗺️ Xaritadan joylashgan joyingizni jo'nating\n4. ✅ 'Lokatsiyani jo\'natish' ni bosing",
            'RU': "📍 Для отправки местоположения:\n\n1. Нажмите на скрепку (правый нижний угол)\n2. Выберите 'Геолокация'\n3. Отправьте ваше местоположение с карты\n4. Нажмите 'Отправить местоположение'",
            'EN': "📍 To send location:\n\n1. Click the paperclip (bottom right corner)\n2. Select 'Location'\n3. Send your location from the map\n4. Click 'Send Location'"
        }
        
        keyboard = ReplyKeyboardMarkup(
            keyboard=[[KeyboardButton(text="⬅️ Orqaga")]],
            resize_keyboard=True
        )
        
        await message.answer(texts[language], reply_markup=keyboard)

    async def handle_user_location(self, message: types.Message, language: str):
        """Foydalanuvchi lokatsiyasini qabul qilish"""
        location = message.location
        lat = location.latitude
        lon = location.longitude
        
        # Foydalanuvchi lokatsiyasini saqlash
        self.user_data[message.from_user.id] = {'lat': lat, 'lon': lon}
        
        success_texts = {
            'UZ': "📍 Lokatsiya qabul qilindi! Kerakli joy turini tanlang:",
            'RU': "📍 Местоположение получено! Выберите нужный тип места:",
            'EN': "📍 Location received! Please select the type of place you need:"
        }
        
        await message.answer(
            success_texts[language],
            reply_markup=self.create_main_keyboard(language)
        )

    def create_main_keyboard(self, language: str):
        """Tilga qarab asosiy inline keyboard yaratish"""
        texts = {
            'UZ': {
                'hospital': '🏥 Kasalxona',
                'pharmacy': '💊 Dorixona',
                'bank': '🏦 Bank',
                'hotel': '🏨 Mehmonxona',
                'restaurant': '🍴 Restoran',
                'cafe': '☕ Kafe',
                'car_repair': '🔧 Autoservis',
                'convenience': '🛒 Do\'konlar',
                'police': '🚓 Politsiya',
                'place_of_worship': '🕌 Machit',
                'fuel': '⛽ Yaqligi',
                'charging_station': '🔌 ElektrMobil'
            },
            'RU': {
                'hospital': '🏥 Больница',
                'pharmacy': '💊 Аптека',
                'bank': '🏦 Банк',
                'hotel': '🏨 Отель',
                'restaurant': '🍴 Ресторан',
                'cafe': '☕ Кафе',
                'car_repair': '🔧 Автосервис',
                'convenience': '🛒 Магазины',
                'police': '🚓 Полиция',
                'place_of_worship': '🕌 Мечеть',
                'fuel': '⛽ Заправка',
                'charging_station': '🔌 Электромобиль'
            },
            'EN': {
                'hospital': '🏥 Hospital',
                'pharmacy': '💊 Pharmacy',
                'bank': '🏦 Bank',
                'hotel': '🏨 Hotel',
                'restaurant': '🍴 Restaurant',
                'cafe': '☕ Cafe',
                'car_repair': '🔧 Auto Service',
                'convenience': '🛒 Shops',
                'police': '🚓 Police',
                'place_of_worship': '🕌 Mosque',
                'fuel': '⛽ Fuel Station',
                'charging_station': '🔌 EV Charging'
            }
        }
        
        t = texts[language]
        keyboard = [
            [
                InlineKeyboardButton(text=t['hospital'], callback_data='amenity_hospital'),
                InlineKeyboardButton(text=t['pharmacy'], callback_data='amenity_pharmacy')
            ],
            [
                InlineKeyboardButton(text=t['bank'], callback_data='amenity_bank'),
                InlineKeyboardButton(text=t['hotel'], callback_data='tourism_hotel')
            ],
            [
                InlineKeyboardButton(text=t['restaurant'], callback_data='amenity_restaurant'),
                InlineKeyboardButton(text=t['cafe'], callback_data='amenity_cafe')
            ],
            [
                InlineKeyboardButton(text=t['car_repair'], callback_data='shop_car_repair'),
                InlineKeyboardButton(text=t['convenience'], callback_data='shop_convenience')
            ],
            [
                InlineKeyboardButton(text=t['police'], callback_data='amenity_police'),
                InlineKeyboardButton(text=t['place_of_worship'], callback_data='amenity_place_of_worship')
            ],
            [
                InlineKeyboardButton(text=t['fuel'], callback_data='amenity_fuel'),
                InlineKeyboardButton(text=t['charging_station'], callback_data='amenity_charging_station')
            ]
        ]
        return InlineKeyboardMarkup(inline_keyboard=keyboard)

    async def get_places_from_osm(self, lat: float, lon: float, amenity_type: str, radius: int = 10000):
        """OpenStreetMap dan berilgan koordinatalar atrofidagi joylarni qidiradi"""
        overpass_url = "http://overpass-api.de/api/interpreter"
        
        if amenity_type == 'hotel':
            query = f"""
            [out:json][timeout:25];
            (
              node["tourism"="hotel"](around:{radius},{lat},{lon});
              way["tourism"="hotel"](around:{radius},{lat},{lon});
              relation["tourism"="hotel"](around:{radius},{lat},{lon});
            );
            out center;
            """
        elif amenity_type in ['car_repair', 'convenience']:
            query = f"""
            [out:json][timeout:25];
            (
              node["shop"="{amenity_type}"](around:{radius},{lat},{lon});
              way["shop"="{amenity_type}"](around:{radius},{lat},{lon});
              relation["shop"="{amenity_type}"](around:{radius},{lat},{lon});
            );
            out center;
            """
        else:
            query = f"""
            [out:json][timeout:25];
            (
              node["amenity"="{amenity_type}"](around:{radius},{lat},{lon});
              way["amenity"="{amenity_type}"](around:{radius},{lat},{lon});
              relation["amenity"="{amenity_type}"](around:{radius},{lat},{lon});
            );
            out center;
            """
        
        try:
            async with aiohttp.ClientSession() as session:
                async with session.post(overpass_url, data=query) as response:
                    if response.status == 200:
                        data = await response.json()
                        return data.get('elements', [])
                    else:
                        return []
        except Exception as e:
            logger.error(f"Error fetching data from OSM: {e}")
            return []

    def calculate_distance(self, lat1, lon1, lat2, lon2):
        """Ikki nuqta orasidagi masofani metrlarda hisoblaydi"""
        R = 6371000
        lat1_rad = math.radians(lat1)
        lat2_rad = math.radians(lat2)
        delta_lat = math.radians(lat2 - lat1)
        delta_lon = math.radians(lon2 - lon1)
        
        a = (math.sin(delta_lat/2) * math.sin(delta_lat/2) +
             math.cos(lat1_rad) * math.cos(lat2_rad) *
             math.sin(delta_lon/2) * math.sin(delta_lon/2))
        c = 2 * math.atan2(math.sqrt(a), math.sqrt(1-a))
        
        return R * c

    def get_place_name(self, element, language: str):
        """Elementdan joy nomini olish - tilga qarab"""
        tags = element.get('tags', {})
        
        name_fields = {
            'UZ': ['name:uz', 'name:uz_latn', 'name'],
            'RU': ['name:ru', 'name'],
            'EN': ['name:en', 'name']
        }
        
        for name_field in name_fields.get(language, ['name']):
            if name_field in tags and tags[name_field]:
                name_value = str(tags[name_field]).strip()
                if name_value and name_value != '':
                    return name_value
        
        amenity = tags.get('amenity') or tags.get('tourism') or tags.get('shop')
        if amenity:
            type_name = self.AMENITY_MAPPING.get(amenity, {}).get(language, amenity)
            return f"{type_name}"
        
        unknown_texts = {
            'UZ': "Noma'lum",
            'RU': "Неизвестно",
            'EN': "Unknown"
        }
        return unknown_texts[language]

    async def handle_category_callback(self, callback: types.CallbackQuery, language: str):
        """Kategoriya callbacklarini boshqarish"""
        user_id = callback.from_user.id
        
        if user_id not in self.user_data:
            error_texts = {
                'UZ': "Iltimos, avval lokatsiya jo'nating!",
                'RU': "Пожалуйста, сначала отправьте местоположение!",
                'EN': "Please send your location first!"
            }
            await callback.answer(error_texts[language], show_alert=True)
            return
        
        user_lat = self.user_data[user_id]['lat']
        user_lon = self.user_data[user_id]['lon']
        
        callback_data = callback.data
        category_type = callback_data.split('_', 1)[1]
        
        category_info = self.AMENITY_MAPPING.get(category_type, {'name': category_type, 'icon': '📍'})
        category_name = category_info.get(language, category_info['name'])
        category_icon = category_info['icon']
        
        searching_texts = {
            'UZ': f"{category_name} qidirilmoqda...",
            'RU': f"Поиск {category_name}...",
            'EN': f"Searching for {category_name}..."
        }
        
        await callback.answer(searching_texts[language])
        
        places = await self.get_places_from_osm(user_lat, user_lon, category_type)
        
        if not places:
            not_found_texts = {
                'UZ': f"❌ {category_icon} {category_name} topilmadi. 10 km radiusda hech qanday {category_name} yo'q.",
                'RU': f"❌ {category_icon} {category_name} не найдено. В радиусе 10 км нет {category_name}.",
                'EN': f"❌ {category_icon} {category_name} not found. No {category_name} within 10 km radius."
            }
            await callback.message.answer(not_found_texts[language])
            return
        
        places_with_distance = []
        for place in places:
            place_lat, place_lon = self.get_coordinates(place)
            if place_lat and place_lon:
                distance = self.calculate_distance(user_lat, user_lon, place_lat, place_lon)
                places_with_distance.append((place, distance))
        
        places_with_distance.sort(key=lambda x: x[1])
        
        if not places_with_distance:
            error_texts = {
                'UZ': f"❌ {category_icon} {category_name} topildi, lekin koordinatalar aniqlanmadi.",
                'RU': f"❌ {category_icon} {category_name} найдено, но координаты не определены.",
                'EN': f"❌ {category_icon} {category_name} found, but coordinates not determined."
            }
            await callback.message.answer(error_texts[language])
            return
        
        result_text = f"{category_icon} <b>{category_name}</b>:\n\n"
        
        for i, (place, distance) in enumerate(places_with_distance[:8], 1):
            place_name = self.get_place_name(place, language)
            address = self.get_address(place, language)
            place_lat, place_lon = self.get_coordinates(place)
            
            map_url = f"https://yandex.uz/maps/?ll={place_lon}%2C{place_lat}&pt={place_lon},{place_lat}&z=16"
            
            result_text += f"{i}️⃣ <b>{place_name}</b>\n"
            result_text += f"📍 {address}\n"
            result_text += f"📏 {int(distance)} m\n"
            result_text += f"🔗 <a href='{map_url}'>📍 {self.get_map_text(language)}</a>\n"
            result_text += "────────────────────\n\n"
        
        await callback.message.answer(
            result_text,
            parse_mode='HTML',
            disable_web_page_preview=True
        )

    def get_coordinates(self, element):
        """Elementdan koordinatalarni olish"""
        if 'lat' in element and 'lon' in element:
            return element['lat'], element['lon']
        elif 'center' in element:
            return element['center']['lat'], element['center']['lon']
        return None, None

    def get_address(self, element, language: str):
        """Elementdan manzilni olish"""
        tags = element.get('tags', {})
        address_parts = []
        
        street_fields = ['addr:street', 'street']
        city_fields = ['addr:city', 'city']
        
        for field in street_fields:
            if field in tags and tags[field]:
                address_parts.append(tags[field])
                break
        
        for field in city_fields:
            if field in tags and tags[field]:
                address_parts.append(tags[field])
                break
        
        if address_parts:
            return ", ".join(address_parts)
        
        no_address_texts = {
            'UZ': "Manzil ko'rsatilmagan",
            'RU': "Адрес не указан",
            'EN': "Address not specified"
        }
        return no_address_texts[language]

    def get_map_text(self, language: str):
        """Xarita matnini tilga qarab qaytarish"""
        texts = {
            'UZ': "Ochiq xarita",
            'RU': "Открыть карту",
            'EN': "Open map"
        }
        return texts[language]

# Ma'lumotlar bazasi bilan ishlash
class Database:
    def __init__(self, db_path='users.db'):
        self.db_path = db_path
        self.init_db()

    def init_db(self):
        conn = sqlite3.connect(self.db_path)
        cursor = conn.cursor()
        cursor.execute('''
            CREATE TABLE IF NOT EXISTS users (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER UNIQUE,
                username TEXT,
                language TEXT DEFAULT 'UZ',
                registered_date TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        ''')
        conn.commit()
        conn.close()

    def add_user(self, user_id, username):
        conn = sqlite3.connect(self.db_path)
        cursor = conn.cursor()
        try:
            cursor.execute('''
                INSERT OR IGNORE INTO users (user_id, username) 
                VALUES (?, ?)
            ''', (user_id, username))
            conn.commit()
        except Exception as e:
            logger.error(f"Error adding user: {e}")
        finally:
            conn.close()

    def get_all_users_count(self):
        conn = sqlite3.connect(self.db_path)
        cursor = conn.cursor()
        cursor.execute('SELECT COUNT(*) FROM users')
        count = cursor.fetchone()[0]
        conn.close()
        return count

    def get_all_users(self):
        conn = sqlite3.connect(self.db_path)
        cursor = conn.cursor()
        cursor.execute('SELECT user_id FROM users')
        users = [row[0] for row in cursor.fetchall()]
        conn.close()
        return users

    def update_user_language(self, user_id, language):
        conn = sqlite3.connect(self.db_path)
        cursor = conn.cursor()
        cursor.execute('''
            UPDATE users SET language = ? WHERE user_id = ?
        ''', (language, user_id))
        conn.commit()
        conn.close()

db = Database()
chatgpt_manager = ChatGPTManager(bot)
location_manager = LocationManager(bot)

# Klaviaturalar
def get_language_keyboard():
    keyboard = [
        [KeyboardButton(text="🇺🇿 UZ"), KeyboardButton(text="🇷🇺 RU")],
        [KeyboardButton(text="🇬🇧 EN")]
    ]
    return ReplyKeyboardMarkup(
        keyboard=keyboard,
        resize_keyboard=True,
        input_field_placeholder="Tilni tanlang / Выберите язык / Choose language"
    )

def get_main_menu_keyboard():
    keyboard = [
        [
            KeyboardButton(text="Instagram", web_app=WebAppInfo(url="https://instagram.com")),
            KeyboardButton(text="YouTube", web_app=WebAppInfo(url="https://youtube.com"))
        ],
        [
            KeyboardButton(text="Televizor Telegram", web_app=WebAppInfo(url="https://bepultvuz.github.io/BoxMeta/"))
        ],
        [
            KeyboardButton(text="Meta BOX 🎁")
        ],
        [
            KeyboardButton(text="GPT Fast⚡️"),
            KeyboardButton(text="Yaqin Joy 📍")
        ],
        [
            KeyboardButton(text="Adminga Murojaat ☎️")
        ]
    ]
    return ReplyKeyboardMarkup(
        keyboard=keyboard,
        resize_keyboard=True,
        input_field_placeholder="Kerakli bo'limni tanlang"
    )

def get_admin_keyboard():
    keyboard = [
        [KeyboardButton(text="Allusers")],
        [KeyboardButton(text="Xabar xammaga")],
        [KeyboardButton(text="⬅️ Orqaga")]
    ]
    return ReplyKeyboardMarkup(
        keyboard=keyboard,
        resize_keyboard=True
    )

def get_back_keyboard():
    keyboard = [
        [KeyboardButton(text="⬅️ Orqaga")]
    ]
    return ReplyKeyboardMarkup(
        keyboard=keyboard,
        resize_keyboard=True
    )

# Matnlar
WELCOME_TEXT = {
    'UZ': "🇺🇿 Xush kelibsiz!\nQuyidagi tillardan o'zingizga qulayini tanlang.",
    'RU': "🇷🇺 Добро пожаловать!\nВыберите удобный для себя язык.",
    'EN': "🇬🇧 Welcome!\nPlease select your preferred language."
}

MAIN_MENU_TEXT = {
    'UZ': """🤖 BOX META — bu sizning Telegram'dagi universal yordamchingiz.

👋🏾 Xush kelibsiz!
Bu yerda sizga kerak bo'lgan barcha narsalar jamlangan:

💭 Aqlli ChatGPT Pro — sizning sun'iy intellekt asosidagi shaxsiy yordamchingiz.
🎬 TV, Netflix, Megogo, Okko, Ivi, PremierOne va Amedia — barchasi bepul.
🌐 TOP platformalar: YouTube, Twitch, Instagram, VK, Facebook, X (Twitter) 
📍 Yaqin joylar: kafe, dorixona, yoqilg'i quyish shoxobchalari (AZS) va sizga yaqin boshqa joylar.""",
    'RU': """🤖 BOX META — ваш универсальный помощник в Telegram.

👋🏾 Добро пожаловать!
Здесь собрано все, что вам нужно:

💭 Умный ChatGPT Pro — ваш личный помощник на основе искусственного интеллекта.
🎬 TV, Netflix, Megogo, Okko, Ivi, PremierOne и Amedia — все бесплатно.
🌐 ТОП платформы: YouTube, Twitch, Instagram, VK, Facebook, X (Twitter)
📍 Близкие места: кафе, аптеки, АЗС и другие места рядом с вами.""",
    'EN': """🤖 BOX META — your universal assistant in Telegram.

👋🏾 Welcome!
Everything you need is collected here:

💭 Smart ChatGPT Pro — your personal AI-based assistant.
🎬 TV, Netflix, Megogo, Okko, Ivi, PremierOne and Amedia — all for free.
🌐 TOP platforms: YouTube, Twitch, Instagram, VK, Facebook, X (Twitter)
📍 Nearby places: cafes, pharmacies, gas stations (AZS) and other places near you."""
}

META_BOX_TEXT = {
    'UZ': """✨ Tez kunda mutlaqo BEPUL ko'rishiz mumkin bo'ladi:

🎬 Netflix
🎞 Okko
📺 Amedia
🍿 iVi

📌 20-dekabr — botning katta yangilanish kuni!
Siz yana ko'plab qiziqarli imkoniyatlar va qo'shimchalarga ega bo'lasiz! 🚀

Kuting... eng zo'rlar oldinda! 😎🔥""",
    'RU': """✨ Скоро вы сможете смотреть абсолютно БЕСПЛАТНО:

🎬 Netflix
🎞 Okko
📺 Amedia
🍿 iVi

📌 20 декабря — день большого обновления бота!
Вас ждет еще больше интересных возможностей и дополнений! 🚀

Ждите... самое лучшее впереди! 😎🔥""",
    'EN': """✨ Coming soon you'll be able to watch absolutely FREE:

🎬 Netflix
🎞 Okko
📺 Amedia
🍿 iVi

📌 December 20th — the day of the big bot update!
You'll get even more interesting features and additions! 🚀

Wait... the best is yet to come! 😎🔥"""
}

ADMIN_CONTACT_TEXT = {
    'UZ': "Bot adminlari: @itswest va @Tamerkhan",
    'RU': "Администраторы бота: @itswest и @Tamerkhan", 
    'EN': "Bot administrators: @itswest and @Tamerkhan"
}

# Handlers
@dp.message(Command("start"))
async def cmd_start(message: types.Message, state: FSMContext):
    user_id = message.from_user.id
    username = message.from_user.username
    
    # Foydalanuvchini bazaga qo'shish
    db.add_user(user_id, username)
    
    # Til tanlash bosqichi
    await state.set_state(UserState.choosing_language)
    
    # Barcha tillardagi welcome matnini yuborish
    full_welcome_text = "🇺🇿 Xush kelibsiz!\nQuyidagi tillardan o'zingizga qulayini tanlang.\n\n🇷🇺 Добро пожаловать!\nВыберите удобный для себя язык.\n\n🇬🇧 Welcome!\nPlease select your preferred language."
    
    await message.answer(
        full_welcome_text,
        reply_markup=get_language_keyboard()
    )

@dp.message(UserState.choosing_language, F.text.in_(["🇺🇿 UZ", "🇷🇺 RU", "🇬🇧 EN"]))
async def process_language_choice(message: types.Message, state: FSMContext):
    # Matndan til kodini ajratib olish
    text = message.text
    if "UZ" in text:
        language = "UZ"
    elif "RU" in text:
        language = "RU"
    elif "EN" in text:
        language = "EN"
    else:
        language = "UZ"  # Default
    
    user_id = message.from_user.id
    
    # Foydalanuvchi tilini yangilash
    db.update_user_language(user_id, language)
    
    # Asosiy menyuga o'tish
    await state.set_state(UserState.main_menu)
    
    await message.answer(
        MAIN_MENU_TEXT[language],
        reply_markup=get_main_menu_keyboard()
    )

@dp.message(Command("admin"))
async def cmd_admin(message: types.Message, state: FSMContext):
    user_id = message.from_user.id
    
    # Faqat adminlar uchun
    if user_id not in ADMINS:
        await message.answer("Bu buyruq faqat adminlar uchun!")
        return
    
    await state.set_state(UserState.admin_menu)
    await message.answer(
        "Admin paneliga xush kelibsiz!",
        reply_markup=get_admin_keyboard()
    )

@dp.message(UserState.admin_menu, F.text == "Allusers")
async def admin_allusers(message: types.Message):
    user_id = message.from_user.id
    
    if user_id not in ADMINS:
        await message.answer("Bu funksiya faqat adminlar uchun!")
        return
    
    users_count = db.get_all_users_count()
    await message.answer(f"Botdagi jami foydalanuvchilar soni: {users_count}")

@dp.message(UserState.admin_menu, F.text == "Xabar xammaga")
async def admin_broadcast_start(message: types.Message, state: FSMContext):
    user_id = message.from_user.id
    
    if user_id not in ADMINS:
        await message.answer("Bu funksiya faqat adminlar uchun!")
        return
    
    await message.answer(
        "Xammaga yuboriladigan xabarni kiriting:",
        reply_markup=get_back_keyboard()
    )
    await state.set_state(UserState.waiting_broadcast_message)

@dp.message(F.text == "⬅️ Orqaga")
async def back_button(message: types.Message, state: FSMContext):
    current_state = await state.get_state()
    
    if current_state == UserState.admin_menu:
        await state.set_state(UserState.main_menu)
        await message.answer(
            "Asosiy menyuga qaytingiz",
            reply_markup=get_main_menu_keyboard()
        )
    elif current_state == UserState.waiting_broadcast_message:
        await state.set_state(UserState.admin_menu)
        await message.answer(
            "Admin paneliga qaytingiz",
            reply_markup=get_admin_keyboard()
        )
    elif current_state == UserState.chatgpt_session:
        await state.set_state(UserState.main_menu)
        await message.answer(
            MAIN_MENU_TEXT['UZ'],
            reply_markup=get_main_menu_keyboard()
        )
    elif current_state == UserState.location_session:
        await state.set_state(UserState.main_menu)
        await message.answer(
            MAIN_MENU_TEXT['UZ'],
            reply_markup=get_main_menu_keyboard()
        )

@dp.message(UserState.main_menu, F.text)
async def handle_main_menu(message: types.Message, state: FSMContext):
    text = message.text
    
    # Foydalanuvchi tilini olish
    user_language = "UZ"  # Default til
    
    if text == "Adminga Murojaat ☎️":
        await message.answer(ADMIN_CONTACT_TEXT[user_language])
    
    elif text == "Meta BOX 🎁":
        await message.answer(META_BOX_TEXT[user_language])
    
    elif text == "GPT Fast⚡️":
        await state.set_state(UserState.chatgpt_session)
        await chatgpt_manager.start_chatgpt(message, user_language)
    
    elif text == "Yaqin Joy 📍":
        await state.set_state(UserState.location_session)
        await location_manager.show_location_menu(message, user_language)

# ChatGPT xabarlarini boshqarish
@dp.message(UserState.chatgpt_session)
async def handle_chatgpt_messages(message: types.Message, state: FSMContext):
    user_language = "UZ"  # Default til
    await chatgpt_manager.handle_message(message, user_language)

# Location xabarlarini boshqarish
@dp.message(UserState.location_session, F.location)
async def handle_location_messages(message: types.Message, state: FSMContext):
    user_language = "UZ"  # Default til
    await location_manager.handle_user_location(message, user_language)

# Location callbacklarini boshqarish
@dp.callback_query(F.data.startswith('amenity_') | F.data.startswith('tourism_') | F.data.startswith('shop_'))
async def handle_location_callbacks(callback: types.CallbackQuery, state: FSMContext):
    user_language = "UZ"  # Default til
    await location_manager.handle_category_callback(callback, user_language)

# Web app tugmalari uchun handler (agar kerak bo'lsa)
@dp.message(UserState.main_menu, F.text.in_(["Instagram", "YouTube", "Televizor Telegram"]))
async def handle_web_app_buttons(message: types.Message):
    # Web app tugmalari bosilganda, ular avtomatik ravishda web app ni ochadi
    # Bu handler faqat qo'shimcha ma'lumot berish uchun
    await message.answer(f"{message.text} web ilovasi ochilmoqda...")

# Broadcast message handler
@dp.message(UserState.waiting_broadcast_message, F.text)
async def process_broadcast_message(message: types.Message, state: FSMContext):
    user_id = message.from_user.id
    
    if user_id not in ADMINS:
        await message.answer("Bu funksiya faqat adminlar uchun!")
        return
    
    if message.text == "⬅️ Orqaga":
        await state.set_state(UserState.admin_menu)
        await message.answer(
            "Admin paneliga qaytingiz",
            reply_markup=get_admin_keyboard()
        )
        return
    
    broadcast_text = message.text
    users = db.get_all_users()
    
    success_count = 0
    fail_count = 0
    
    await message.answer("Xabar yuborilmoqda...")
    
    for user in users:
        try:
            await bot.send_message(user, broadcast_text)
            success_count += 1
            await asyncio.sleep(0.05)  # Rate limit uchun
        except Exception as e:
            logger.error(f"Xabar yuborishda xatolik {user}: {e}")
            fail_count += 1
    
    await message.answer(
        f"Xabar yuborish yakunlandi!\n"
        f"✅ Muvaffaqiyatli: {success_count}\n"
        f"❌ Xatolik: {fail_count}"
    )
    
    await state.set_state(UserState.admin_menu)
    await message.answer(
        "Admin paneliga qaytingiz",
        reply_markup=get_admin_keyboard()
    )

# Boshqa barcha xabarlar uchun
@dp.message()
async def handle_other_messages(message: types.Message):
    await message.answer("Iltimos, menyudan kerakli bo'limni tanlang yoki /start buyrug'ini bosing.")

async def main():
    logger.info("Bot ishga tushdi...")
    await dp.start_polling(bot)

if __name__ == "__main__":

    asyncio.run(main())
