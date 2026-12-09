import re

from game.engine import legal, view

INTENTS = {
    "pick": (
        r"зам[ок]|замк|калитк|отмыч|скважин",
        r"откр|отпер|отпир|вскр|взлом|взламы|ковыр|проверн",
    ),
    "call": (r"смотрител|хозяйк", r"позв|зов|зват|оклик|зва|крик|попрос"),
    "search": (
        r"шкаф|полк|запасн.{0,12}стекл|линз",
        r"обыск|обыщ|обыс|осмотр|осматр|ищу|ищем|искать|поищ|найти|провер|поиск",
    ),
    "climb": (
        r"лестниц|ступен|наверх|наверху|башн|площадк|к фонарю",
        r"подн|подним|подъ|взбир|взоб|иду|пойд|идти|пойти|вверх|лез|залез",
    ),
    "repair": (r"линз|оправ|стекл|фонар", r"устан|встав|влож|закреп|почин|верн|постав"),
    "signal": (
        r"колокол|веревк|веревоч|канат|шнур|фал|набат|три удар",
        r"звон|зазвон|позвон|звен|удар|бью|бить|дерг|дерн|сигнал|тян|раскач|дерга|дерну|отби|отбить",
    ),
}
OPTIONS = r"доступн|вариант|что (?:я |мне )?(?:могу|можно|делать|сделать)|каки[еx] (?:есть )?(?:действ|ход)|что дальше|как действовать"
READ = r"проч|чита|читать|написан|текст|содерж|что (?:в|на) "
NOTE = r"записк|карточк|письм"
NEGATIVE = r"\b(?:не|вместо|кроме)\b"


def normalized(text):
    return " ".join(text.lower().replace("ё", "е").split()).strip(" .!?")


def matches(text, game, state):
    phrase = normalized(text)
    available = legal(game, state)
    if re.search(NEGATIVE, phrase):
        return []
    ids = {
        action
        for action, (target, verb) in INTENTS.items()
        if re.search(target, phrase) and re.search(verb, phrase)
    }
    exact = [a for a in available if normalized(a["label"]) == phrase]
    if exact:
        return exact
    return [a for a in available if a["id"] in ids] if len(ids) == 1 else []


def local_answer(game, state, text, action=False):
    phrase = normalized(text)
    public = view(game, state)
    answer = None
    if re.search(NOTE, phrase) and (re.search(READ, phrase) or not action):
        answer = (
            public["reading"]
            or "У Ники сейчас нет записки или карточки, которую можно прочесть."
        )
    elif not action:
        if re.search(OPTIONS, phrase):
            answer = (
                "Сейчас можно: " + "; ".join(public["actions"]) + "."
                if public["actions"]
                else "Приключение завершено."
            )
        elif re.search(r"инвентар|снаряж|сумк|с собой|вещи|в карман|предметы", phrase):
            answer = "В сумке: " + ", ".join(public["inventory"]) + "."
        elif re.search(
            r"кто я|кто такая ника|о геро|о персонаже|как меня зовут|моя цель|моя задач",
            phrase,
        ):
            hero = public["hero"]
            answer = f"{hero['name']}. {hero['bio']} Задача: {hero['goal']}"
        elif re.search(
            r"мое состояние|мо[её] самочувствие|как .*себя чувств|здоровье", phrase
        ):
            answer = public["condition"]
        elif re.search(r"где я|где нахож|что вокруг|что .*вижу", phrase):
            answer = public["description"]
        elif re.search(r"замок|калитк", phrase) and state["scene"] != "gate":
            answer = "Калитка уже позади. " + public["description"]
    return dict(text=answer, sources=[]) if answer else None


def clarification(game, state, text=""):
    public = view(game, state)
    place = public["title"] + ". "
    if state["scene"] != "gate" and re.search(r"замок|замк|калитк", normalized(text)):
        place = "Калитка осталась позади. " + place
    return (
        place
        + "Не удалось связать эту реплику с действием здесь. Можно "
        + " или ".join(a[:1].lower() + a[1:] for a in public["actions"])
        + ". Что делает Ника?"
    )
