"""Rank whole review components; low confidence is not a no-change decision."""
import numpy as np


def seed_grade(row):
    """Reuse existing local evidence; no truth, temporal vote or new model."""
    if row.get('change_typ') not in ('added','removed'):
        return 1  # Width proposals already passed the dedicated width gates.
    if row.get('v2_patch_state')=='strong_change':return 2
    if row.get('v2_publication_level') in ('Confirmed','Probable'):return 1
    # A road confidently extracted in one period alone does not corroborate change.
    # Legacy records without either grading input remain reviewable.
    if not any(isinstance(row.get(k),str) and row[k].strip()
               for k in ('v2_patch_state','v2_publication_level')):return 1
    return 0


def attach_review_grades(objects,seeds,membership):
    """Keep weak continuations when any constituent supports the whole object."""
    objects=objects.copy();objects['review_grade']=1;objects['review_grade_version']=2
    for object_id,group in membership.groupby('object_id') if len(membership) else []:
        local=seeds.iloc[group.seed_id.to_numpy(int)]
        objects.loc[objects.object_id.eq(object_id),'review_grade']=max(
            (seed_grade(row) for row in local.to_dict('records')),default=1)
    return objects


def select_review(public,intervals):
    """Only unapproved Auto presence components with explicit low grade exit."""
    public=public.copy();public['review_lvl']='medium';selected=[];audit=[]
    for index,row in public.iterrows():
        grade=1;reason='existing_width_gate'
        local=intervals.loc[intervals.change_typ.eq(row.change_typ)]
        if 'change_src' in local:local=local.loc[local.change_src.eq(row.get('change_src','AUTO'))]
        local=local.loc[local.geometry.intersects(row.geometry)]
        if not local.empty:
            local=local.loc[local.geometry.intersection(row.geometry).area>1e-8]
        linked=('truth_id' in local and local.truth_id.fillna('').astype(str).str.strip().ne('').any())
        if row.get('change_src','AUTO')!='AUTO' or linked:
            level='reference';reason='explicit_reference_preserved'
        elif row.change_typ not in ('added','removed'):
            level='medium'
        elif (local.empty or 'review_grade' not in local or 'review_grade_version' not in local
              or not local.review_grade_version.eq(2).all() or not local.review_grade.isin([0,1,2]).all()):
            level='medium';reason='ungraded_cache_preserved'
        else:
            grade=int(local.review_grade.max());level=('low','medium','high')[grade]
            reason=('weak_extraction_difference','existing_probable_or_confirmed_change','strong_raw_image_change')[grade]
        keep=level!='low';selected.append(keep);public.at[index,'review_lvl']=level
        audit.append(dict(change_id=str(row.change_id),change_typ=str(row.change_typ),
            review_level=level,selected=keep,reason=reason,
            interpretation='review_priority_only_not_confirmed_change_or_no_change'))
    mask=np.asarray(selected,dtype=bool)
    return public.loc[mask].copy(),public.loc[~mask].copy(),audit
