import json
import pytest
import httpx
from PIL import Image
from pydantic import ValidationError
from nail_media.service.part_review import parse_part, analyze_part

@pytest.mark.parametrize("part,evidence,confidence,expected",[
    ("手部",["手掌","手指"],"95%","hand"),
    (" FOOT ","脚趾","0.8","foot"),
    ("两者","手足",1,"both"),
    ("不确定","无法判断",0,"unknown"),
])
def test_normalization(part,evidence,confidence,expected):
    raw=json.dumps(dict(nail_part=part,evidence=evidence,confidence=confidence),ensure_ascii=False)
    result=parse_part("```json\n"+raw+"\n```")
    assert result["nail_part"]==expected
    assert isinstance(result["evidence"],str)
    assert 0<=result["confidence"]<=1

@pytest.mark.parametrize("patch",[
    {"nail_part":"maybe"},{"confidence":"101%"},{"confidence":"95"},
    {"confidence":True},{"evidence":[]},{"evidence":["ok",1]},
    {"extra":"unexpected"},{"confidence":None},
])
def test_no_fabrication(patch):
    with pytest.raises(ValidationError):
        parse_part(json.dumps(dict({"nail_part":"hand","evidence":"visible","confidence":0.9},**patch)))

def test_retry_actual_http_contract(tmp_path):
    image=tmp_path/"test.png"
    Image.new("RGB",(300,300)).save(image)
    calls=[]
    def handler(request):
        body=json.loads(request.content)
        calls.append(body)
        assert body["options"]["num_predict"]==1024
        assert body["format"]["properties"]["nail_part"]["enum"]==["hand","foot","both","unknown"]
        content='{"nail_part":' if len(calls)==1 else json.dumps({"nail_part":"手部","evidence":["手指"],"confidence":"90%"})
        return httpx.Response(200,json={"message":{"content":content}})
    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        assert analyze_part(image,"qwen2.5vl:7b",client=client)["nail_part"]=="hand"
    assert len(calls)==2
    assert "上次格式校验失败" in calls[1]["messages"][0]["content"]

def test_persistent_invalid_output(tmp_path):
    image=tmp_path/"test.png"
    Image.new("RGB",(300,300)).save(image)
    calls=[]
    def handler(request):
        calls.append(request)
        return httpx.Response(200,json={"message":{"content":"{}"}})
    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        with pytest.raises(ValidationError):
            analyze_part(image,"qwen2.5vl:7b",client=client)
    assert len(calls)==2
