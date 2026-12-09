import re

from game.engine import legal, view

INTENTS = {
    "pick": (
        r"зам[ок]|замк|калитк|отмыч|скважин",
        r"откр|отпер|отпир|вскр|взлом|взламы|ковыр|проверн",
    ),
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
LOOK = re.compile(
    r"(?:я )?(?:(?:хочу|пытаюсь|решаю|попробую) )?"
    r"(?:(?:внимательно )?(?:осмотреться|осматриваюсь|осмотрюсь|оглядеться|оглядываюсь|оглянусь)"
    r"(?: вокруг| по сторонам| получше)?|(?:посмотреть|смотреть|смотрю|гляжу) (?:вокруг|по сторонам))"
)


def normalized(text):
    return " ".join(text.lower().replace("ё", "е").split()).strip(" .!?")


USE_ITEM = re.compile(
    r"(?:я )?(?:(?:хочу|попробую|пытаюсь) )?"
    r"(?:использовать|использую|применить|применю|применяю|воспользоваться|воспользуюсь) "
    r"(?:(?P<lens>(?:запасн(?:ую|ой) )?линз(?:у|ой))|(?P<lockpick>(?:набор(?:ом)? отмычек|отмычк(?:у|ой|и|ами))))"
)


def used_item(text):
    match = USE_ITEM.fullmatch(normalized(text))
    return match.lastgroup if match else None


VAGUE = set(
    "я ну да ладно попробую ка пробую хочу сделать делаю сделаю делаем что нибудь то как не знаю действие действую давай просто это там".split()
)


def candidates(text, game, state):
    phrase = normalized(text)
    available = legal(game, state)
    if game["id"] == "backrooms":
        exact = [a for a in available if named_action(a, phrase)]
        if exact:
            return exact, False
        if (
            not set(re.findall(r"[а-яa-z]+", phrase)) - VAGUE
            or any(
                named_action(a, phrase)
                for location in game["scenes"]
                for a in location["actions"]
            )
            or any(
                phrase in (normalized(location["title"]), normalized(exit_["label"]))
                for location in game["scenes"]
                for exit_ in location["exits"]
            )
        ):
            return [], False
        return available, True
    item = used_item(text)
    if item and game["version"] >= 2:
        return [a for a in available if a["item"] == item], False
    words = set(re.findall(r"[а-яa-z]+", phrase))
    if not words - VAGUE:
        return [], False
    exact = [a for a in available if normalized(a["label"]) == phrase]
    if exact:
        return exact, False
    called = r"механик" if game["version"] >= 3 else r"смотрител|хозяйк"
    intents = dict(INTENTS, call=(called, r"позв|зов|зват|оклик|зва|крик|попрос"))
    if game["version"] >= 5:
        intents.update(
            call=(
                r"механик|помощ|помоги|на подмогу",
                r"позв|зов|зват|оклик|зва|крик|попрос|помоги",
            ),
            scout=(
                r"обход|обойн|обойти|забор|оград|лаз|дыр|другой (?:путь|вход)",
                r"ищу|ищем|искать|поищ|найти|осмотр|осматр|обойти|обхожу|провер",
            ),
            crawl=(
                r"забор|оград|лаз|дыр|доск|пролез|пролезу",
                r"пролез|пролезть|лезу|протис|полз|прополз",
            ),
            free=(
                r"ремень|лямк|пряжк|сумк|выбр|вылез|освобо",
                r"отцеп|расстег|сним|снять|выбр|вылез|освобо",
            ),
        )
    mentioned = {k for k, (target, _) in intents.items() if re.search(target, phrase)}
    recognized = {k for k in mentioned if re.search(intents[k][1], phrase)}
    if recognized and not re.search(NEGATIVE, phrase):
        return (
            [a for a in available if a["id"] in recognized]
            if len(recognized) == 1
            else []
        ), False
    return [a for a in available if not mentioned or a["id"] in mentioned], True


def named_action(action, phrase):
    return any(
        normalized(label) == phrase
        for label in (action["label"], *action.get("aliases", []))
    )


def local_answer(game, state, text, action=False):
    phrase = normalized(text)
    public = view(game, state)
    answer = None
    if LOOK.fullmatch(phrase):
        answer = public["description"]
    elif (
        game["id"] == "beacon"
        and re.search(NOTE, phrase)
        and (re.search(READ, phrase) or not action)
    ):
        answer = (
            public["reading"]
            or "У Ники сейчас нет записки или карточки, которую можно прочесть."
        )
    elif not action:
        if "exits" in public and re.search(
            r"карт[ауеы]|куда|переход|соседн|где .*был", phrase
        ):
            answer = (
                "Отсюда можно: "
                + ", ".join(public["exits"])
                + ". Посещены: "
                + ", ".join(r["room"] for r in public["map"])
                + "."
            )
        elif "hp" in state and re.search(r"жизн|здоров|хп|самочувств|состояни", phrase):
            answer = f"{public['condition']}. Здоровье: {state['hp']} из 3."
        elif re.search(OPTIONS, phrase):
            answer = (
                "Можно осмотреться. Доступные действия: "
                + "; ".join(public["actions"])
                + "."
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
        elif (
            state["scene"] in ("hall", "tower")
            and re.search(r"замок|калитк", phrase)
            and re.search(r"откры|отпер|вскры|заперт|снова", phrase)
        ):
            answer = "Калитка уже позади. " + public["description"]
    return dict(text=answer, sources=[]) if answer else None


def clarification(game, state, text=""):
    public = view(game, state)
    place = public["title"] + ". "
    if game["id"] == "backrooms":
        if (
            state["scene"] == "vestibule"
            and "key" not in state["items"]
            and re.search(r"ключ|двер|откр|отпер", normalized(text))
        ):
            return "На двери скважина с нулём. В сумке пока нет подходящего ключа. Можно вернуться в бассейн."
        return (
            place + "Здесь можно: " + "; ".join(public["actions"]) + ". Что ты делаешь?"
        )
    item = used_item(text)
    if item and game["version"] >= 2 and item not in state["items"]:
        place += "В сумке сейчас: " + ", ".join(public["inventory"]) + ". "
    if (
        state["scene"] == "hall"
        and game["version"] >= 4
        and ("delayed" if game["version"] >= 5 else "alarm") in state["facts"]
        and re.search(r"шкаф|линз|полк", normalized(text))
    ):
        place += "На поиски у шкафа уже нет времени. "
    if state["scene"] in ("hall", "tower") and re.search(
        r"замок|замк|калитк", normalized(text)
    ):
        place = "Калитка осталась позади. " + place
    return (
        place
        + "Не удалось связать эту реплику с действием здесь. Можно "
        + " или ".join(a[:1].lower() + a[1:] for a in public["actions"])
        + ". Что делает Ника?"
    )
