"""Local context estimate only. Never use this as a billing receipt."""
import re
_IMAGE=1024  # coarse local allowance
_DATA=re.compile(r'data:(?:image|audio|video|application)/[^,; \n]+(?:;[^, \n]*)?;base64,[\w+/=\-]+',re.I)
def estimate(value):
    if not value:
        return 0
    if isinstance(value,str):
        count=0
        if 'data:' in value.lower() and 'base64,' in value.lower():
            value,count=_DATA.subn('',value)
        cn=sum('\u4e00'<=ch<='\u9fff' for ch in value)
        return int(cn*.6+(len(value)-cn)/4)+count*_IMAGE
    if isinstance(value,(list,tuple)):
        return sum(map(estimate,value))
    if isinstance(value,dict):
        if value.get('type') in ('image_url','input_image','image','input_audio','video_url','file'):
            return _IMAGE
        return sum(_IMAGE if k in ('image_url','image_base64','file_data','audio_url','video_url') and v else estimate(v)
                   for k,v in value.items() if k not in ('type','role','id','tool_call_id','metadata'))
    if hasattr(value,'model_dump'):
        return estimate(value.model_dump())
    return estimate(str(value))
