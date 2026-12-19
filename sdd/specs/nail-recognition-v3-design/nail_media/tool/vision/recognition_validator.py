from jsonschema import Draft202012Validator

def validate(data, schema):
    issues = [e.message for e in Draft202012Validator(schema).iter_errors(data)]
    if issues:
        return issues
    if data['visible_nails'] == 0 and (data['nail_shape'] != '未知' or data['nail_length'] != '未知'):
        issues.append('NO_VISIBLE_NAIL')
    if (data['ratio'] is None) != (data['measurement_status'] == 'unavailable'):
        issues.append('MEASUREMENT_CONFLICT')
    for field in ('shape','length'):
        if data['nail_'+field] != '未知' and not data[field+'_evidence'].strip():
            issues.append('MISSING_'+field.upper()+'_EVIDENCE')
    if (data['visible_nails'] <= 1 or '未知' in (data['nail_shape'],data['nail_length'])) and not data['review_reasons']:
        issues.append('REVIEW_REQUIRED')
    return issues
