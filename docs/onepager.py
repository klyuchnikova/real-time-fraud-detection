from pathlib import Path
from reportlab.pdfgen import canvas
from reportlab.lib.colors import HexColor
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.lib.pagesizes import A4

root = Path(__file__).resolve().parent
for name, font in [
    ("regular", "DejaVuSans"),
    ("bold", "DejaVuSans-Bold"),
    ("serif", "DejaVuSerif"),
]:
    pdfmetrics.registerFont(
        TTFont(name, f"/usr/share/fonts/truetype/dejavu/{font}.ttf")
    )
c = canvas.Canvas(str(root / "beacon.pdf"), pagesize=A4)
c.setTitle("Погасший маяк · текстовый ИИ-мастер")
w, h = A4


def box(x, y, width, height, color):
    c.setFillColor(HexColor(color))
    c.rect(x, h - y - height, width, height, stroke=0, fill=1)


def line(x, y, content, font="regular", size=11, color="#18343b"):
    c.setFont(font, size)
    c.setFillColor(HexColor(color))
    c.drawString(x, h - y, content)


box(0, 0, w, h, "#f8f6ee")
box(0, 0, w, 190, "#18343b")
line(38, 42, "MLOps   /   Финальный проект", size=11, color="#e9cd91")
line(36, 101, "Погасший маяк", "serif", 37, "#ffffff")
line(
    38,
    140,
    "Одиночное текстовое приключение с локальным ИИ-мастером",
    size=12,
    color="#ebeee7",
)
line(38, 166, "Ульяна Ключникова", size=10, color="#e9cd91")
line(38, 232, "Для кого", "bold", 17)
line(38, 258, "Для игрока, который хочет пройти короткую партию в своём темпе.")
line(38, 278, "Цель — подать сигнал кораблю до того, как он приблизится к рифам.")
line(38, 326, "Один ход", "bold", 17)
for i, (title, desc) in enumerate(
    [
        ("Реплика", "Вопрос или действие"),
        ("Карточка", "Подтверждение"),
        ("Бросок", "Сохранение исхода"),
    ]
):
    x = 38 + 175 * i
    box(x, 347, 163, 66, "#e1e9e3")
    line(x + 10, 373, title, "bold", 13)
    line(x + 10, 394, desc, size=9)
line(38, 455, "Данные и модели", "bold", 17)
line(38, 480, "Авторский сценарий: 3 сцены, 4 действия и 2 финала. PostgreSQL")
line(38, 500, "хранит версии мира, открытые факты и историю бросков. E5 ищет")
line(38, 520, "доступные правила в pgvector. Для Qwen2.5-7B сервер собирает")
line(38, 540, "JSON Schema из допустимых действий текущей сцены.")
line(38, 586, "Сервис", "bold", 17)
line(38, 611, "Сайт → FastAPI → PostgreSQL / outbox → Kafka → воркер → llama.cpp.")
line(38, 631, "Метрики, события и трассы хода доступны через Grafana.")
box(30, 670, w - 60, 120, "#18343b")
line(46, 697, "Проверка structured output", "bold", 14, "#e9cd91")
line(
    46,
    722,
    "Технический пилот на RTX 5060 Ti с Qwen3-4B: 8/8 валидных ответов,",
    size=10,
    color="#ffffff",
)
line(
    46,
    741,
    "5/8 верно распознанных действий. Медиана TTFT с кешем — 24,66 мс,",
    size=10,
    color="#ffffff",
)
line(
    46,
    760,
    "без кеша — 40,11 мс. По восемь разных реплик на режим.",
    size=10,
    color="#ffffff",
)
c.showPage()
c.save()
