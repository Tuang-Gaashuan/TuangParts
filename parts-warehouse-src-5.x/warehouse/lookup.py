"""在本机进行工程值查找和好友库存候选索引。"""
import re
from collections import defaultdict
from warehouse import withdraw_match as match

_UNIT=r"(?:[mMuUnNpPkKrR]?(?:Ω|ω|欧姆?|(?i:ohms?)|[FfHh])|[rRkKM])"
_SPACE=re.compile(r"(?<=\d)\s+(?="+_UNIT+r"(?:\s|$))")


def terms(text):
    text=match._unify_micro(text).strip()
    query=[]
    for word in _SPACE.sub("",text).split():
        cat=match.infer_value_cat(word)
        key=match.norm_value(cat,word)
        query.append((word.casefold(),cat,key))
    return query


def contains(query, fields, name, spec):
    details=match._unify_micro(" ".join(str(x or "") for x in fields)).casefold()
    part=str(name or "")+" "+str(spec or "")
    for token,cat,value in query:
        if match.explicit_code(token):
            if not re.search(r"(?<![a-z0-9_-])"+re.escape(token)+r"(?![a-z0-9_-])",details):
                return False
            continue
        if value is not None:
            actual=match.norm_value(cat,part)
            if actual is not None:
                if actual!=value:
                    return False
                continue
        if token not in details:
            return False
    return True


def keys_for(need):
    name=str(need.get("name") or "").strip()
    cat=match.category_of(need)
    value=match.norm_value(cat, name+" "+str(need.get("spec") or ""))
    return cat, (("name",match._norm_name(name)),("code",match.item_code(need)),("value",value))


def candidates(choices,needs):
    """按本次需求的值类型、型号、立创码建索引，最终仍经 offer_fit 逐项核参数。"""
    lookups=[keys_for(it) for it in needs]
    cats={cat for cat,_ in lookups if cat in match.VALUE_CATS}
    store=defaultdict(list)
    for i,offer in enumerate(choices):
        name=str(offer.get("name") or "").strip()
        text=name+" "+str(offer.get("spec") or "")
        keys=[("name",match._norm_name(name)),("code",match.item_code(offer))]
        keys.extend(("value",match.norm_value(cat,text)) for cat in cats)
        for key in keys:
            if key[1]:
                store[key].append(i)
    for _,keys in lookups:
        indexes={i for key in keys if key[1] for i in store.get(key,())}
        yield [choices[i] for i in sorted(indexes)]
