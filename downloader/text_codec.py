"""인코딩된 텍스트 블록(AES-CBC / Hangul 11-bit AES-GCM) 자동 복호화 유틸리티."""

from __future__ import annotations

import base64
import hashlib
import os
import re
import unicodedata
from typing import Iterable, Optional

try:
    from Cryptodome.Cipher import AES
    from Cryptodome.Util.Padding import pad, unpad
except ImportError:
    try:
        from Crypto.Cipher import AES  # type: ignore
        from Crypto.Util.Padding import pad, unpad  # type: ignore
    except ImportError:
        AES = None  # type: ignore
        pad = None  # type: ignore
        unpad = None  # type: ignore

_ZERO_WIDTH_RE = re.compile(r"[\u200B-\u200D\uFEFF]")
_READABLE_RE = re.compile(r"^[\x20-\x7E\uAC00-\uD7A3\u1100-\u11FF\u3130-\u318F\r\n\t\s]+$")
_AES_TOKEN_RE = re.compile(r"(?<![A-Za-z0-9/])[A-Za-z0-9+/_-]{24,}={0,2}(?![A-Za-z0-9/])")

_KC_ITER = 100000
_KC_DEFPW = "KC1-open"
_DEFAULT_AES_KEY = "mungmungmungmung"

_KC_TAB_STR = "가각간갇갈갉갊감갑값갓갔강갖갗같갚갛개객갠갤갬갭갯갰갱갸갹갼걀걋걍걔걘걜거걱건걷걸걺검겁것겄겅겆겉겊겋게겐겔겜겝겟겠겡겨격겪견겯결겸겹겻겼경곁계곈곌곕곗고곡곤곧골곪곬곯곰곱곳공곶과곽관괄괆괌괍괏광괘괜괠괩괬괭괴괵괸괼굄굅굇굉교굔굘굡굣구국군굳굴굵굶굻굼굽굿궁궂궈궉권궐궜궝궤궷귀귁귄귈귐귑귓규균귤그극근귿글긁금급긋긍긔기긱긴긷길긺김깁깃깅깆깊까깍깎깐깔깖깜깝깟깠깡깥깨깩깬깰깸깹깻깼깽꺄꺅꺌꺼꺽꺾껀껄껌껍껏껐껑께껙껜껨껫껭껴껸껼꼇꼈꼍꼐꼬꼭꼰꼲꼴꼼꼽꼿꽁꽂꽃꽈꽉꽐꽜꽝꽤꽥꽹꾀꾄꾈꾐꾑꾕꾜꾸꾹꾼꿀꿇꿈꿉꿋꿍꿎꿔꿜꿨꿩꿰꿱꿴꿸뀀뀁뀄뀌뀐뀔뀜뀝뀨끄끅끈끊끌끎끓끔끕끗끙끝끼끽낀낄낌낍낏낑나낙낚난낟날낡낢남납낫났낭낮낯낱낳내낵낸낼냄냅냇냈냉냐냑냔냘냠냥너넉넋넌널넒넓넘넙넛넜넝넣네넥넨넬넴넵넷넸넹녀녁년녈념녑녔녕녘녜녠노녹논놀놂놈놉놋농높놓놔놘놜놨뇌뇐뇔뇜뇝뇟뇨뇩뇬뇰뇹뇻뇽누눅눈눋눌눔눕눗눙눠눴눼뉘뉜뉠뉨뉩뉴뉵뉼늄늅늉느늑는늘늙늚늠늡늣능늦늪늬늰늴니닉닌닐닒님닙닛닝닢다닥닦단닫달닭닮닯닳담답닷닸당닺닻닿대댁댄댈댐댑댓댔댕댜더덕덖던덛덜덞덟덤덥덧덩덫덮데덱덴델뎀뎁뎃뎄뎅뎌뎐뎔뎠뎡뎨뎬도독돈돋돌돎돐돔돕돗동돛돝돠돤돨돼됐되된될됨됩됫됴두둑둔둘둠둡둣둥둬뒀뒈뒝뒤뒨뒬뒵뒷뒹듀듄듈듐듕드득든듣들듦듬듭듯등듸디딕딘딛딜딤딥딧딨딩딪따딱딴딸땀땁땃땄땅땋때땍땐땔땜땝땟땠땡떠떡떤떨떪떫떰떱떳떴떵떻떼떽뗀뗄뗌뗍뗏뗐뗑뗘뗬또똑똔똘똥똬똴뙈뙤뙨뚜뚝뚠뚤뚫뚬뚱뛔뛰뛴뛸뜀뜁뜅뜨뜩뜬뜯뜰뜸뜹뜻띄띈띌띔띕띠띤띨띰띱띳띵라락란랄람랍랏랐랑랒랖랗래랙랜랠램랩랫랬랭랴략랸럇량러럭런럴럼럽럿렀렁렇레렉렌렐렘렙렛렝려력련렬렴렵렷렸령례롄롑롓로록론롤롬롭롯롱롸롼뢍뢨뢰뢴뢸룀룁룃룅료룐룔룝룟룡루룩룬룰룸룹룻룽뤄뤘뤠뤼뤽륀륄륌륏륑류륙륜률륨륩륫륭르륵른를름릅릇릉릊릍릎리릭린릴림립릿링마막만많맏말맑맒맘맙맛망맞맡맣매맥맨맬맴맵맷맸맹맺먀먁먈먕머먹먼멀멂멈멉멋멍멎멓메멕멘멜멤멥멧멨멩며멱면멸몃몄명몇몌모목몫몬몰몲몸몹못몽뫄뫈뫘뫙뫼묀묄묍묏묑묘묜묠묩묫무묵묶문묻물묽묾뭄뭅뭇뭉뭍뭏뭐뭔뭘뭡뭣뭬뮈뮌뮐뮤뮨뮬뮴뮷므믄믈믐믓미믹민믿밀밂밈밉밋밌밍및밑바박밖밗반받발밝밞밟밤밥밧방밭배백밴밸뱀뱁뱃뱄뱅뱉뱌뱍뱐뱝버벅번벋벌벎범법벗벙벚베벡벤벧벨벰벱벳벴벵벼벽변별볍볏볐병볕볘볜보복볶본볼봄봅봇봉봐봔봤봬뵀뵈뵉뵌뵐뵘뵙뵤뵨부북분붇불붉붊붐붑붓붕붙붚붜붤붰붸뷔뷕뷘뷜뷩뷰뷴뷸븀븃븅브븍븐블븜븝븟비빅빈빌빎빔빕빗빙빚빛빠빡빤빨빪빰빱빳빴빵빻빼빽뺀뺄뺌뺍뺏뺐뺑뺘뺙뺨뻐뻑뻔뻗뻘뻠뻣뻤뻥뻬뼁뼈뼉뼘뼙뼛뼜뼝뽀뽁뽄뽈뽐뽑뽕뾔뾰뿅뿌뿍뿐뿔뿜뿟뿡쀼쁑쁘쁜쁠쁨쁩삐삑삔삘삠삡삣삥사삭삯산삳살삵삶삼삽삿샀상샅새색샌샐샘샙샛샜생샤샥샨샬샴샵샷샹섀섄섈섐섕서석섞섟선섣설섦섧섬섭섯섰성섶세섹센셀셈셉셋셌셍셔셕션셜셤셥셧셨셩셰셴셸솅소속솎손솔솖솜솝솟송솥솨솩솬솰솽쇄쇈쇌쇔쇗쇘쇠쇤쇨쇰쇱쇳쇼쇽숀숄숌숍숏숑수숙순숟술숨숩숫숭숯숱숲숴쉈쉐쉑쉔쉘쉠쉥쉬쉭쉰쉴쉼쉽쉿슁슈슉슐슘슛슝스슥슨슬슭슴습슷승시식신싣실싫심십싯싱싶싸싹싻싼쌀쌈쌉쌌쌍쌓쌔쌕쌘쌜쌤쌥쌨쌩썅써썩썬썰썲썸썹썼썽쎄쎈쎌쏀쏘쏙쏜쏟쏠쏢쏨쏩쏭쏴쏵쏸쐈쐐쐤쐬쐰쐴쐼쐽쑈쑤쑥쑨쑬쑴쑵쑹쒀쒔쒜쒸쒼쓩쓰쓱쓴쓸쓺쓿씀씁씌씐씔씜씨씩씬씰씸씹씻씽아악안앉않알앍앎앓암압앗았앙앝앞애액앤앨앰앱앳앴앵야약얀얄얇얌얍얏양얕얗얘얜얠얩어억언얹얻얼얽얾엄업없엇었엉엊엌엎에엑엔엘엠엡엣엥여역엮연열엶엷염엽엾엿였영옅옆옇예옌옐옘옙옛옜오옥온올옭옮옰옳옴옵옷옹옻와왁완왈왐왑왓왔왕왜왝왠왬왯왱외왹왼욀욈욉욋욍요욕욘욜욤욥욧용우욱운울욹욺움웁웃웅워웍원월웜웝웠웡웨웩웬웰웸웹웽위윅윈윌윔윕윗윙유육윤율윰윱윳융윷으윽은을읊음읍읏응읒읓읔읕읖읗의읜읠읨읫이익인일읽읾잃임입잇있잉잊잎자작잔잖잗잘잚잠잡잣잤장잦재잭잰잴잼잽잿쟀쟁쟈쟉쟌쟎쟐쟘쟝쟤쟨쟬저적전절젊점접젓정젖제젝젠젤젬젭젯젱져젼졀졈졉졌졍졔조족존졸졺좀좁좃종좆좇좋좌좍좔좝좟좡좨좼좽죄죈죌죔죕죗죙죠죡죤죵주죽준줄줅줆줌줍줏중줘줬줴쥐쥑쥔쥘쥠쥡쥣쥬쥰쥴쥼즈즉즌즐즘즙즛증지직진짇질짊짐집짓징짖짙짚짜짝짠짢짤짧짬짭짯짰짱째짹짼쨀쨈쨉쨋쨌쨍쨔쨘쨩쩌쩍쩐쩔쩜쩝쩟쩠쩡쩨쩽쪄쪘쪼쪽쫀쫄쫌쫍쫏쫑쫓쫘쫙쫠쫬쫴쬈쬐쬔쬘쬠쬡쭁쭈쭉쭌쭐쭘쭙쭝쭤쭸쭹쮜쮸쯔쯤쯧쯩찌찍찐찔찜찝찡찢찧차착찬찮찰참찹찻찼창찾채책챈챌챔챕챗챘챙챠챤챦챨챰챵처척천철첨첩첫첬청체첵첸첼쳄쳅쳇쳉쳐쳔쳤쳬쳰촁초촉촌촐촘촙촛총촤촨촬촹최쵠쵤쵬쵭쵯쵱쵸춈추축춘출춤춥춧충춰췄췌췐취췬췰췸췹췻췽츄츈츌츔츙츠측츤츨츰츱츳층치칙친칟칠칡침칩칫칭카칵칸칼캄캅캇캉캐캑캔캘캠캡캣캤캥캬캭컁커컥컨컫컬컴컵컷컸컹케켁켄켈켐켑켓켕켜켠켤켬켭켯켰켱켸코콕콘콜콤콥콧콩콰콱콴콸쾀쾅쾌쾡쾨쾰쿄쿠쿡쿤쿨쿰쿱쿳쿵쿼퀀퀄퀑퀘퀭퀴퀵퀸퀼큄큅큇큉큐큔큘큠크큭큰클큼큽킁키킥킨킬킴킵킷킹타탁탄탈탉탐탑탓탔탕태택탠탤탬탭탯탰탱탸턍터턱턴털턺텀텁텃텄텅테텍텐텔템텝텟텡텨텬텼톄톈토톡톤톨톰톱톳"
_KC_REV = {ch: idx for idx, ch in enumerate(_KC_TAB_STR)}


def _clean_text(s: str) -> str:
    return _ZERO_WIDTH_RE.sub("", s or "")


def _is_readable(s: str) -> bool:
    if not s or not s.strip():
        return False
    return bool(_READABLE_RE.match(s)) or ("http://" in s) or ("https://" in s) or ("magnet:" in s)


def looks_like_kc_text(text: str) -> bool:
    if not text or len(text) < 28:
        return False
    norm = unicodedata.normalize("NFC", _clean_text(text))
    hit = 0
    total = 0
    for ch in norm:
        if ch in (" ", "\n", "\r", "\t", ",", "."):
            continue
        total += 1
        if ch in _KC_REV:
            hit += 1
    return hit >= 24 and (hit / max(total, 1)) >= 0.75


def _kc_decode_bits(text: str) -> Optional[bytes]:
    norm = unicodedata.normalize("NFC", _clean_text(text))
    bits_parts: list[str] = []
    for ch in norm:
        idx = _KC_REV.get(ch)
        if idx is not None:
            bits_parts.append(f"{idx:011b}")
    bits = "".join(bits_parts)
    if len(bits) < 11 * 24:
        return None
    k = bits.rfind("1")
    if k < 0 or (k % 8) != 0 or (len(bits) - k) > 11:
        return None
    byte_len = k // 8
    if byte_len < 33:
        return None
    out = bytes(int(bits[i * 8 : i * 8 + 8], 2) for i in range(byte_len))
    if out[0] != 1:
        return None
    return out


def _kc_encode_bits(blob: bytes, seed: int = 0x9E3779B9) -> str:
    nbits = len(blob) * 8 + 1
    nsym = (nbits + 10) // 11
    r = (seed & 0xFFFFFFFF) or 0x9E3779B9

    def _next_r() -> int:
        nonlocal r
        r = ((r * 1664525) + 1013904223) & 0xFFFFFFFF
        return (r >> 16) & 0x7FFF

    word = 0
    words = 0
    wlen = 2 + (_next_r() % 3)
    slen = 4 + (_next_r() % 6)
    out: list[str] = []
    total_data_bits = len(blob) * 8
    for i in range(nsym):
        v = 0
        for k in range(11):
            bit = i * 11 + k
            if bit < total_data_bits:
                b = (blob[bit >> 3] >> (7 - (bit & 7))) & 1
            elif bit == total_data_bits:
                b = 1
            else:
                b = 0
            v = (v << 1) | b
        out.append(_KC_TAB_STR[v])
        word += 1
        if word == wlen and i + 1 < nsym:
            word = 0
            wlen = 1 + (_next_r() % 4)
            if wlen == 1 and (_next_r() & 1):
                wlen = 3
            words += 1
            if words == slen:
                words = 0
                slen = 4 + (_next_r() % 6)
                out.append(".")
            elif _next_r() % 9 == 0:
                out.append(",")
            out.append(" ")
    out.append(".")
    return "".join(out)


def try_kc_decrypt(text: str, password: str = "") -> Optional[str]:
    if AES is None or not text:
        return None
    try:
        blob = _kc_decode_bits(text)
        if not blob or len(blob) < 33:
            return None
        salt = blob[1:17]
        data = blob[17:]
        if len(data) <= 16:
            return None
        ct, tag = data[:-16], data[-16:]
        pw = unicodedata.normalize("NFC", password) if password else _KC_DEFPW
        dk = hashlib.pbkdf2_hmac("sha256", pw.encode("utf-8"), salt, _KC_ITER, dklen=44)
        key_bytes, nonce = dk[:32], dk[32:44]
        cipher = AES.new(key_bytes, AES.MODE_GCM, nonce=nonce)
        cipher.update(b"\x01")
        pt = cipher.decrypt_and_verify(ct, tag)
        decoded = pt.decode("utf-8")
        return decoded if decoded else None
    except Exception:
        return None


def kc_encrypt(plain_text: str, password: str = "") -> Optional[str]:
    if AES is None or not plain_text:
        return None
    try:
        cleaned = _clean_text(plain_text).strip().replace("\r\n", "\n")
        if not cleaned:
            return None
        salt = os.urandom(16)
        pw = unicodedata.normalize("NFC", password) if password else _KC_DEFPW
        dk = hashlib.pbkdf2_hmac("sha256", pw.encode("utf-8"), salt, _KC_ITER, dklen=44)
        key_bytes, nonce = dk[:32], dk[32:44]
        cipher = AES.new(key_bytes, AES.MODE_GCM, nonce=nonce)
        cipher.update(b"\x01")
        ct, tag = cipher.encrypt_and_digest(cleaned.encode("utf-8"))
        blob = b"\x01" + salt + ct + tag
        seed = salt[0] | (salt[5] << 8) | (salt[9] << 16)
        return _kc_encode_bits(blob, seed)
    except Exception:
        return None


def try_aes_cbc_decrypt(cipher_text: str, secret_key: str = _DEFAULT_AES_KEY) -> Optional[str]:
    if AES is None or unpad is None or not cipher_text:
        return None
    try:
        sanitized = re.sub(r"[\s\n\r\t]+", "", _clean_text(cipher_text))
        sanitized = sanitized.replace("-", "+").replace("_", "/")
        if len(sanitized) < 24:
            return None
        rem = len(sanitized) % 4
        if rem:
            sanitized += "=" * (4 - rem)
        cipher_bytes = base64.b64decode(sanitized, validate=True)
        if not cipher_bytes or (len(cipher_bytes) % 16) != 0:
            return None
        key_bytes = secret_key.encode("utf-8").ljust(16, b"\x00")[:16]
        for iv in (key_bytes, b"\x00" * 16):
            try:
                cipher = AES.new(key_bytes, AES.MODE_CBC, iv=iv)
                pt = unpad(cipher.decrypt(cipher_bytes), 16)
                decoded = pt.decode("utf-8")
                if _is_readable(decoded):
                    return decoded
            except Exception:
                continue
        return None
    except Exception:
        return None


def aes_cbc_encrypt(plain_text: str, secret_key: str = _DEFAULT_AES_KEY) -> Optional[str]:
    if AES is None or pad is None or not plain_text:
        return None
    try:
        cleaned = _clean_text(plain_text)
        if not cleaned:
            return None
        key_bytes = secret_key.encode("utf-8").ljust(16, b"\x00")[:16]
        cipher = AES.new(key_bytes, AES.MODE_CBC, iv=key_bytes)
        ct = cipher.encrypt(pad(cleaned.encode("utf-8"), 16))
        return base64.b64encode(ct).decode("ascii")
    except Exception:
        return None


def try_smart_decrypt_token(
    raw: str,
    *,
    kc_passwords: Optional[Iterable[str]] = None,
    aes_keys: Optional[Iterable[str]] = None,
) -> Optional[str]:
    """단일 문자열에 대해 KC1(AES-GCM) 또는 AES-CBC 복호화를 시도합니다."""
    cleaned = _clean_text(raw).strip()
    if not cleaned:
        return None

    keys_aes = list(aes_keys) if aes_keys else [_DEFAULT_AES_KEY]
    if _DEFAULT_AES_KEY not in keys_aes:
        keys_aes.append(_DEFAULT_AES_KEY)

    if looks_like_kc_text(cleaned):
        pws = list(kc_passwords) if kc_passwords else []
        if "" not in pws:
            pws.append("")
        for pw in pws:
            res = try_kc_decrypt(cleaned, pw)
            if res:
                # 2차 암호화(AES-CBC) 중첩 해제
                for ak in keys_aes:
                    inner = try_aes_cbc_decrypt(res, ak)
                    if inner:
                        return inner
                return res
        return None

    for ak in keys_aes:
        res = try_aes_cbc_decrypt(cleaned, ak)
        if res:
            return res
    return None


def decode_encoded_blocks_in_text(
    text: str,
    *,
    kc_passwords: Optional[Iterable[str]] = None,
    aes_keys: Optional[Iterable[str]] = None,
) -> str:
    """여러 줄 텍스트 내부의 KC1 한글 블록 및 AES-CBC 토큰을 원문 문맥을 유지하며 복호화 치환합니다."""
    if not text or AES is None:
        return text or ""

    out = text

    # 1. 전체 텍스트가 단일 KC1 블록인 경우
    if looks_like_kc_text(out):
        dec = try_smart_decrypt_token(out, kc_passwords=kc_passwords, aes_keys=aes_keys)
        if dec:
            return dec

    # 2. 문단/줄 단위 KC1 블록 탐지 및 치환
    if any(ch in _KC_REV for ch in out):
        lines = out.splitlines()
        new_lines: list[str] = []
        i = 0
        while i < len(lines):
            ln = lines[i]
            if looks_like_kc_text(ln):
                dec = try_smart_decrypt_token(ln, kc_passwords=kc_passwords, aes_keys=aes_keys)
                if dec:
                    new_lines.append(dec)
                    i += 1
                    continue
            # 연속된 여러 줄이 하나의 KC1 블록을 이루는 경우(최대 6줄 결합 시도)
            if len(ln.strip()) >= 10 and looks_like_kc_text(ln + " " * 20):
                pass
            combined_hit = False
            if len(ln.strip()) >= 8:
                buf = [ln]
                for j in range(i + 1, min(len(lines), i + 6)):
                    nxt = lines[j].strip()
                    if not nxt:
                        break
                    buf.append(lines[j])
                    joined = " ".join(buf)
                    if looks_like_kc_text(joined):
                        dec = try_smart_decrypt_token(joined, kc_passwords=kc_passwords, aes_keys=aes_keys)
                        if dec:
                            new_lines.append(dec)
                            i = j + 1
                            combined_hit = True
                            break
            if not combined_hit:
                new_lines.append(ln)
                i += 1
        out = "\n".join(new_lines)

    # 3. 인라인 AES-CBC 토큰 치환
    def _repl_aes(m: re.Match[str]) -> str:
        tok = m.group(0)
        dec = try_smart_decrypt_token(tok, kc_passwords=kc_passwords, aes_keys=aes_keys)
        if dec and (
            "http://" in dec
            or "https://" in dec
            or "magnet:" in dec
            or len(dec.strip()) >= 8
        ):
            return dec
        return tok

    out = _AES_TOKEN_RE.sub(_repl_aes, out)
    return out
