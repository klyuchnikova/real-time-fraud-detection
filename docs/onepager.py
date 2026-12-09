import csv
from pathlib import Path
from statistics import median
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
line(38, 278, "Порт просит провести шхуну мимо рифов. Ника потеряла ключ от маяка.")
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
line(38, 480, "Войти во двор можно через калитку или лаз под оградой. PostgreSQL")
line(38, 500, "хранит версии мира, открытые факты и историю бросков. E5 ищет")
line(38, 520, "доступные правила в pgvector. Для Qwen2.5-7B сервер собирает")
line(38, 540, "JSON Schema из допустимых действий текущей сцены.")
line(38, 586, "Сервис", "bold", 17)
line(38, 611, "Сайт → FastAPI → PostgreSQL / outbox → Kafka → воркер → llama.cpp.")
line(38, 631, "Метрики, события и трассы хода доступны через Grafana.")
box(30, 670, w - 60, 120, "#18343b")
with (root.parent / "measurements/qwen25-7b-gpu.csv").open() as stream:
    rows = list(csv.DictReader(stream))
cold = [r for r in rows if r["cache"] == "False"]
warm = [r for r in rows if r["cache"] == "True"]


def ttft_ms(group):
    return f"{median(float(r['ttft_ms']) for r in group):.1f}".replace(".", ",")


correct = sum(r["actual"] == r["expected"] for r in warm)
line(46, 697, "Проверка на Qwen2.5-7B", "bold", 14, "#e9cd91")
line(
    46,
    722,
    f"На {len(warm)} репликах все JSON прошли проверку, в {correct} случаях совпало намерение.",
    size=10,
    color="#ffffff",
)
line(
    46,
    741,
    f"RTX 5060 Ti: медиана до первого токена {ttft_ms(cold)} мс без кеша и {ttft_ms(warm)} мс с кешем.",
    size=10,
    color="#ffffff",
)
line(
    46,
    760,
    "E5 вернул нужное правило в первой тройке для всех четырёх вопросов.",
    size=10,
    color="#ffffff",
)
c.showPage()
c.save()
