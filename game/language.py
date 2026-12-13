import re

from game.engine import legal, relative_routes, view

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


def command_text(text):
    phrase = " ".join(text.lower().split()).rstrip(".!")
    return re.sub(r"^(?:я )?хочу(?: |, )(?!(?:ли|чтобы?|(?:я )?хочу)\b)", "", phrase)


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

COAT_NUMBERS = ("перв", "втор", "трет", "четверт", "пят")
COATS_FROM_RIGHT = ("пятое", "четвёртое", "третье", "второе", "первое")
GESTURES = {
    "Подойти ближе": r"подой|подход|подкра|подобр|прибли|протис",
    "Осмотреть": r"осмотр|осматр|рассмотр|рассматр|разгляд|посмотр|взгля|пригля",
    "Прислушаться": r"слуш|прислуш|послуш|ухо|ухом",
    "Понюхать": r"понюх|нюха|принюх|вдох",
    "Потрогать": r"трог|потрог|каса|косну|прикас|прикосн|дотрон|дотраг|глаж|погла|щуп|ощуп|ладон|сжа|сжима",
}


def gestures(text):
    phrase = normalized(text)
    return [
        label
        for label, pattern in GESTURES.items()
        if re.search(r"\b(?:" + pattern + ")", phrase)
    ]


def pocket_request(phrase):
    match = re.fullmatch(
        r"(?:я )?(?:(?:хочу|попробую|попытаться) )?"
        r"(?:провер\w*|обыс\w*|обыщ\w*|пошар\w*|пороюсь|"
        r"(?:за)?сун\w* руку|залез\w*|лезу) "
        r"((?:(?:в|у|на|с|подкладк\w*|карман\w*|пальто|крючк\w*|слева|справа|"
        r"перв\w*|втор\w*|трет\w*|четверт\w*|пят\w*|[1-5])\b\s*)+)",
        phrase,
    )
    if not match:
        return None
    words = match[1].split()
    positions = [
        i
        for i, root in enumerate(COAT_NUMBERS, 1)
        if any(w.startswith(root) or w == str(i) for w in words)
    ]
    if len(positions) != 1:
        return ""
    number = 6 - positions[0] if "справа" in words else positions[0]
    return f"coat_{number}"


def action_aliases(action):
    names = list(filter(None, action.get("aliases", [])))
    if action["item"] == "lens":
        names.append("Использовать линзу")
    elif action["item"] == "lockpick":
        names.append("Использовать отмычки")
    coat = re.fullmatch(r"coat_([1-5])", action["target"])
    if action["id"] == "search" and coat:
        ordinal = COATS_FROM_RIGHT[int(coat[1]) - 1]
        names.append(f"{ordinal} пальто справа")
    return list(dict.fromkeys(names))


def candidates(text, game, state):
    text = command_text(text)
    phrase = normalized(text)
    available = legal(game, state)
    if game["id"] == "backrooms":
        direction = relative_label(phrase)
        if direction and (routes := relative_routes(game, state, available)):
            paths = routes[direction]
            if len(paths) != 1:
                return [], False
            return [a for a in available if a["id"] == "go" and a["label"] == paths[0]], False
        exact = [a for a in available if named_action(a, phrase)]
        if exact:
            return exact, False
        if game["version"] >= 5 and not re.search(NEGATIVE, phrase):
            if state["scene"] == "cloakroom":
                pocket = pocket_request(phrase)
                if pocket is not None:
                    return [
                        a
                        for a in available
                        if a["id"] == "search" and a["target"] == pocket
                    ], False
            if (
                state["scene"] == "gallery"
                and re.search(r"пригля|вгляд|разгляд|рассмотр|рассматр|осмотр", phrase)
                and re.search(r"пятн|ботин|картин|последн.{0,12}холст", phrase)
                and not re.search(
                    r"издалек|издали|от порога|бел[а-я]+ (?:холст|картин)", phrase
                )
            ):
                return [a for a in available if a["target"] == "canvas"], False
            if (
                state["scene"] == "cloakroom"
                and re.search(r"карман|пальто", phrase)
                and re.search(r"провер|обыс|пошар|порою|засун|залез", phrase)
                and not re.search(
                    r"перв|втор|трет|четверт|пят|крайн|последн|розетк|старик|слева|справа|\d",
                    phrase,
                )
            ):
                return [], False
        if (
            not set(re.findall(r"[а-яa-z]+", phrase)) - VAGUE
            or any(
                named_action(a, phrase)
                for location in game["scenes"]
                for a in location["actions"]
            )
            or any(
                route_words(phrase)
                in (
                    route_words(location["title"]),
                    route_words(exit_["label"]),
                    route_words(exit_.get("direction", "")),
                )
                for location in game["scenes"]
                for exit_ in location["exits"]
            )
            or route_words(phrase) in {"назад", "обратно", "налево", "направо", "прямо"}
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


def route_words(text):
    phrase = normalized(text)
    if phrase in {"вернуться", "возвращаюсь", "вернись", "повернуть обратно"}:
        return "назад"
    phrase = re.sub(
        r"^(?:я )?(?:(?:хочу|давай|решаю|выбираю|попробую|попытаться) )?(?:(?:отправляюсь|сворачиваю|свернуть|шагаю|идти|идем|идемте|пошли|пойти|иду|пойду|пройти|пройду|прохожу|перейти|перехожу|возвращаюсь|вернуться|зайти|захожу|войти|вхожу|повернуть|поворачиваю|бегу|направляюсь)\s+)?(?:в сторону |в |во |через )?",
        "",
        phrase,
    )
    return {
        "обратно": "назад",
        "в предыдущую комнату": "назад",
        "предыдущую комнату": "назад",
        "влево": "налево",
        "слева": "налево",
        "левый коридор": "налево",
        "по левому коридору": "налево",
        "вправо": "направо",
        "справа": "направо",
        "правый коридор": "направо",
        "по правому коридору": "направо",
        "вперед": "прямо",
    }.get(phrase, phrase)


def named_action(action, phrase):
    if action["id"] == "go":
        dest = route_words(phrase)
        names = {
            route_words(label)
            for label in [action["label"], *action["aliases"]]
            if label
        }
        title = normalized(action["aliases"][0])
        if title.split() and title.split()[0] not in {
            "к",
            "в",
            "на",
            "за",
            "по",
            "вдоль",
            "под",
        }:
            names.add(title.split()[0])
        destination = route_words(action["label"])
        if title.startswith("галерея ") or title.startswith("приемная "):
            names.add(destination + " " + title.split(" ", 1)[1])
        parts = re.fullmatch(
            r"(налево|направо|прямо|влево|вправо|вперед)\s*,?\s+в (.+)", dest
        )
        if parts:
            return all(route_words(part) in names for part in parts.groups())
        return bool(dest) and dest in names
    return any(
        normalized(label) == phrase
        for label in (action["label"], *action.get("aliases", []))
    )


def relative_label(text):
    direction = route_words(command_text(text))
    if direction in {"прямо", "дальше", "дальше по пути", "продолжить путь", "продолжу путь"}:
        return "Пойти вперёд"
    if direction == "назад":
        return "Пойти назад"
    return None


def route_clarification(state, direction, paths):
    if direction == "Пойти назад":
        if state["scene"] == "laundry" and "photo" in state["facts"] and not state.get("previous_scene"):
            return "Саша смотрит вверх. По гладкому жёлобу обратно не подняться."
        return "Здесь нет обратного прохода."
    if not paths:
        return "Дальше прохода нет."
    options = [p[:1].lower() + p[1:] for p in paths]
    return "Куда пойти дальше — " + ", ".join(options[:-1]) + " или " + options[-1] + "?"


ROUTE_HINT = "Пути из комнаты можно посмотреть в «Подсказке» на панели «Ситуация»."


def action_summary(public):
    if not public["actions"]:
        return "Приключение завершено."
    moves = [
        label for label in public["actions"] if label not in public.get("exits", [])
    ]
    parts = ["Можно осмотреться."]
    if moves:
        parts.append("Доступные действия: " + "; ".join(moves) + ".")
    if public.get("exits"):
        parts.append(ROUTE_HINT)
    return " ".join(parts)


def local_answer(game, state, text, action=False):
    phrase = normalized(command_text(text) if action else text)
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
            r"\bкарт[ауеы]\b|куда|переход|соседн|где .*был", phrase
        ):
            answer = ROUTE_HINT
            if re.search(r"карт|где .*был", phrase):
                answer += (
                    " Посещены: " + ", ".join(r["room"] for r in public["map"]) + "."
                )
        elif "hp" in state and re.search(r"жизн|здоров|хп|самочувств|состояни", phrase):
            answer = f"{public['condition']}. Здоровье: {state['hp']} из 3."
        elif re.search(OPTIONS, phrase):
            answer = action_summary(public)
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
        direction = relative_label(text)
        if direction and (routes := relative_routes(game, state, legal(game, state))):
            paths = routes[direction]
            if len(paths) != 1:
                return route_clarification(state, direction, paths)
        if game["version"] < 8 and route_words(text) == "назад":
            if state["scene"] == "laundry" and "photo" in state["facts"]:
                return "Саша смотрит вверх. По гладкому жёлобу обратно не подняться."
            return "Здесь нет обратного прохода."
        if (
            state["scene"] == "vestibule"
            and "key" not in state["items"]
            and re.search(r"ключ|двер|откр|отпер", normalized(text))
        ):
            if game["version"] >= 5:
                return "Дверь заперта. Чем Саша хочет попробовать её открыть?"
            return "На двери скважина с нулём. В сумке пока нет подходящего ключа. Можно отойти от двери."
        if game["version"] >= 5:
            if state["scene"] == "cloakroom":
                pocket = pocket_request(normalized(text))
                if pocket and pocket in state["facts"]:
                    return "Этот карман уже вывернут. Какое другое пальто проверить?"
                if pocket is not None or (
                    re.search(r"карман|пальто", normalized(text))
                    and re.search(r"обыс|провер|пошар", normalized(text))
                ):
                    return "Какое пальто проверить? Можно указать его место слева или примету."
                return "В гардеробе можно подойти к столу, осмотреть стойки или проверить карман одного из пяти пальто. Что делает Саша?"
            return place + "Что именно Саша хочет сделать?"
        return place + "Что ты делаешь?"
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
