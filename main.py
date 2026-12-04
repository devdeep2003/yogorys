from typing import Optional , Literal
from fastapi import FastAPI, HTTPException , Depends , Query
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session
from db.database import Base , engine , getDB
from db.models import Candidates , Judges , TitleRoundScore, ChampionOfChampionScores , ResultRelease
from utils.scoring_logics import group_scoring , title_round_scoring 
from utils.verifyAdmin import verify_admin
import csv
import io
from fastapi.responses import StreamingResponse
from datetime import datetime, timezone
from sqlalchemy.orm.attributes import flag_modified
from fastapi.middleware.cors import CORSMiddleware

Base.metadata.create_all(bind=engine)

app = FastAPI( title = "Yogorys scoring API" , telemetry={
        "auto_configure": False,
        "tracing": False,
        "metrics": False,
        "logs": False,
    },)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],  # Lock to your frontend URL after deploying
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

ALL_BRACKETS = [
    ("A", "M"),
    ("A", "F"),
    ("B", "M"),
    ("B", "F"),
    ("C", "M"),
    ("C", "F"),
    ("D", "M"),
    ("D", "F"),
    ("E", "F"),
    ("F", "F"),
    ("G", "F"),
    ("SeniorM", "M"),
]


def is_result_released(db: Session, release_key: str) -> bool:
  row = (
      db.query(ResultRelease)
      .filter(ResultRelease.release_key == release_key)
      .first()
  )
  return bool(row and row.is_released)


def _count_unscored(db: Session, release_key: str) -> tuple[int, int]:
  if release_key.startswith("group:"):
    parts = release_key.split(":")
    if len(parts) != 3:
      raise HTTPException(status_code=400, detail="Invalid group release_key")
    _, group_name, gender = parts
    total = (
        db.query(Candidates)
        .filter(Candidates.group_name == group_name, Candidates.gender == gender)
        .count()
    )
    unscored = (
        db.query(Candidates)
        .filter(
            Candidates.group_name == group_name,
            Candidates.gender == gender,
            Candidates.actual_score.is_(None),
        )
        .count()
    )
    return total, unscored

  if release_key == "title":
    total = db.query(TitleRoundScore).count()
    unscored = (
        db.query(TitleRoundScore)
        .filter(TitleRoundScore.actual_score.is_(None))
        .count()
    )
    return total, unscored

  if release_key == "coc":
    total = db.query(ChampionOfChampionScores).count()
    unscored = (
        db.query(ChampionOfChampionScores)
        .filter(ChampionOfChampionScores.actual_score.is_(None))
        .count()
    )
    return total, unscored

  raise HTTPException(status_code=400, detail="Unknown release_key")


@app.get("/admin/releases", status_code=200, dependencies=[Depends(verify_admin)])
def get_admin_releases(db: Session = Depends(getDB)):
  existing = {r.release_key: r for r in db.query(ResultRelease).all()}
  items = []

  for group_name, gender in ALL_BRACKETS:
    key = f"group:{group_name}:{gender}"
    total, unscored = _count_unscored(db, key)
    rec = existing.get(key)
    items.append({
        "release_key": key,
        "label": f"Group {group_name} ({gender})",
        "is_released": bool(rec and rec.is_released),
        "released_at": (
            rec.released_at.isoformat() if rec and rec.released_at else None
        ),
        "total_candidates": total,
        "unscored_count": unscored,
    })

  for key, label in [
      ("title", "Title Round Results & Scores"),
      ("coc", "Champion of Champions Results & Scores"),
  ]:
    total, unscored = _count_unscored(db, key)
    rec = existing.get(key)
    items.append({
        "release_key": key,
        "label": label,
        "is_released": bool(rec and rec.is_released),
        "released_at": (
            rec.released_at.isoformat() if rec and rec.released_at else None
        ),
        "total_candidates": total,
        "unscored_count": unscored,
    })

  return {"releases": items}


@app.post(
    "/admin/releases/{release_key}/release",
    status_code=200,
    dependencies=[Depends(verify_admin)],
)
def release_bracket(
    release_key: str,
    force: bool = Query(default=False),
    db: Session = Depends(getDB),
):
  _, unscored = _count_unscored(db, release_key)
  if unscored > 0 and not force:
    raise HTTPException(
        status_code=400,
        detail=f"Cannot release: {unscored} candidate(s) still unscored.",
    )

  now = datetime.now(timezone.utc)
  rec = (
      db.query(ResultRelease)
      .filter(ResultRelease.release_key == release_key)
      .first()
  )
  if rec:
    rec.is_released = True
    rec.released_at = now
  else:
    db.add(
        ResultRelease(release_key=release_key, is_released=True, released_at=now)
    )

  db.commit()
  return {
      "release_key": release_key,
      "is_released": True,
      "released_at": now.isoformat(),
  }


@app.post(
    "/admin/releases/{release_key}/unrelease",
    status_code=200,
    dependencies=[Depends(verify_admin)],
)
def unrelease_bracket(release_key: str, db: Session = Depends(getDB)):
  _count_unscored(db, release_key)

  rec = (
      db.query(ResultRelease)
      .filter(ResultRelease.release_key == release_key)
      .first()
  )
  if rec:
    rec.is_released = False
    rec.released_at = None
  else:
    db.add(
        ResultRelease(
            release_key=release_key, is_released=False, released_at=None
        )
    )

  db.commit()
  return {"release_key": release_key, "is_released": False, "released_at": None}

ValidGroup = Literal["A", "B", "C", "D", "E", "F", "G", "SeniorM"]

class JudgeCreate(BaseModel):
  judge_name: str = Field(..., min_length=1)

class JudgeResponse(BaseModel):
  id: int
  judge_name: str
  group_judge_id_match: Optional[dict] = None

  class Config:
    from_attributes = True

class LiveGroupJudgeUpdate(BaseModel):
  judge_id: int
  group_name: ValidGroup
  gender: Optional[Literal["M", "F"]] = None
  judge_slot: Optional[int] = Field(
      default=None, ge=1, le=5
  )  
  status: Literal["active", "cleared"] = "active"

class CandidateCreate( BaseModel ) :
    name : str = Field( ... , min_length=1 )
    chest_number : int = Field( ... , ge=0 )
    group_name : str = Field( ... , min_length=1 )
    gender : str = Field ( ... , min_length=1 )
    institute : str = Field(... , min_length=1)
    
class CandidateResponse ( BaseModel ) :
    id : int
    chest_number : int
    name : str 
    group_name : str
    gender : str
    institute : Optional[str] = None
    judge_1_total: Optional[float] = None
    judge_2_total: Optional[float] = None
    judge_3_total: Optional[float] = None
    judge_4_total: Optional[float] = None
    asana_4_score: Optional[float] = None
    total_score: Optional[float] = None
    actual_score: Optional[float] = None
    tie_breaker_score: Optional[float] = None
    
    
    class Config:
        from_attributes=True
        
class GroupScoreInput(BaseModel):
    chest_number : int
    judge_1_score : float
    judge_2_score : float
    judge_3_score : float
    judge_4_score : float
    asana_4_score : float
    
class TitleScoreInput(BaseModel):
    chest_number : int
    judge_1_score : float
    judge_2_score : float
    judge_3_score : float
    judge_4_score : float
    judge_5_score : float    
    
class TitleScoreResponseModel(BaseModel):
    id : int
    chest_number : int
    name : str
    group_name : str
    gender : str
    institute : Optional[str] = None
    judge_1_total: Optional[float] = None
    judge_2_total: Optional[float] = None
    judge_3_total: Optional[float] = None
    judge_4_total: Optional[float] = None
    judge_5_total: Optional[float] = None
    total_score: Optional[float] = None
    actual_score: Optional[float] = None   
    won_title : Optional[bool] = None 
    
    class Config:
        from_attributes = True
        

class ChampionOfChampionScoreInput(BaseModel):
    chest_number : int
    judge_1_score : float
    judge_2_score : float
    judge_3_score : float
    judge_4_score : float
    judge_5_score : float    
    
class ChampionOfChampionScoreResponseModel(BaseModel):
    id : int
    chest_number : int
    name : str
    group_name : str
    gender : str
    institute : Optional[str] = None
    judge_1_total: Optional[float] = None
    judge_2_total: Optional[float] = None
    judge_3_total: Optional[float] = None
    judge_4_total: Optional[float] = None
    judge_5_total: Optional[float] = None
    total_score: Optional[float] = None
    actual_score: Optional[float] = None   
    won_title : Optional[bool] = None 
    
    class Config:
        from_attributes = True
        
    
class PublicResultResponse ( BaseModel ) :
    status : str
    group_name : str
    gender : str
    unscored_count : int = 0
    message : Optional[str] = None
    results : list[CandidateResponse] = []
    
class PublicTitleResult ( BaseModel ) :
    chest_number : int
    name : str
    group_name : str
    gender : str
    actual_score : float
    total_score : float
    title_won : str
    institute : str
    
    

@app.get("/")
def home():
    return {"status" : 200 , "route" : "/"}

@app.get("/health")
def health_check():
    return {"status" : 200 , "route" : "/health"}

@app.post("/admin/createCandidate" , response_model=CandidateResponse , status_code=201 , dependencies=[Depends(verify_admin)] )
def create_candidate(payload : CandidateCreate , db : Session = Depends(getDB)):
    existing_record = db.query(Candidates).filter(Candidates.chest_number == payload.chest_number ).first()
    if existing_record:
        raise HTTPException(status_code=400 , detail=f"Candidate with {payload.chest_number} as chest number already exists.")
    
    candidate = Candidates( name = payload.name.strip() , chest_number = payload.chest_number , group_name = payload.group_name.strip() , gender = payload.gender.strip(), institute = payload.institute.strip())
    
    db.add(candidate)
    db.commit()
    db.refresh(candidate)
    return candidate

@app.get(
    "/admin/getCandidates",
    response_model=list[CandidateResponse],
    status_code=200,
    dependencies=[Depends(verify_admin)],
)
def get_all_candidates(
    group_name: Optional[str] = None,
    gender: Optional[Literal["M", "F"]] = None,
    db: Session = Depends(getDB),
):
  query = db.query(Candidates)
  if group_name:
    query = query.filter(Candidates.group_name == group_name.strip())
  if gender:
    query = query.filter(Candidates.gender == gender)
  return query.order_by(Candidates.chest_number.asc()).all()



@app.post("/admin/group/score" , status_code=200 , response_model=CandidateResponse, dependencies=[Depends(verify_admin)])
def post_group_scores(payload : GroupScoreInput , db : Session = Depends(getDB) ) :
    candidate = db.query(Candidates).filter(payload.chest_number == Candidates.chest_number).first()
    if not candidate:
        raise HTTPException(status_code=404 , detail=f"Candidate with chest number {payload.chest_number} not found")
    judge_group_scores = [payload.judge_1_score , payload.judge_2_score , payload.judge_3_score , payload.judge_4_score ]
    
    total_score , actual_score , tie_score =  group_scoring(judge_group_scores , payload.asana_4_score)
    
    candidate.judge_1_total = payload.judge_1_score
    candidate.judge_2_total = payload.judge_2_score
    candidate.judge_3_total = payload.judge_3_score
    candidate.judge_4_total = payload.judge_4_score
    candidate.asana_4_score = payload.asana_4_score
    candidate.total_score = total_score
    candidate.actual_score = actual_score
    candidate.tie_breaker_score = tie_score
    
    db.commit()
    db.refresh(candidate)
    return candidate


@app.post(
    "/admin/title-round/score",
    response_model=TitleScoreResponseModel,
    status_code=200,
    dependencies=[Depends(verify_admin)],
)
def title_score_submit(payload: TitleScoreInput, db: Session = Depends(getDB)):
  candidate = (
      db.query(TitleRoundScore)
      .filter(TitleRoundScore.chest_number == payload.chest_number)
      .first()
  )
  if not candidate:
    raise HTTPException(
        status_code=404,
        detail=(
            f"Chest Number {payload.chest_number} is not qualified for title"
            " round"
        ),
    )
  judge_title_score = [
      payload.judge_1_score,
      payload.judge_2_score,
      payload.judge_3_score,
      payload.judge_4_score,
      payload.judge_5_score,
  ]
  total_title_score, actual_title_score = title_round_scoring(judge_title_score)
  candidate.judge_1_total = payload.judge_1_score
  candidate.judge_2_total = payload.judge_2_score
  candidate.judge_3_total = payload.judge_3_score
  candidate.judge_4_total = payload.judge_4_score
  candidate.judge_5_total = payload.judge_5_score
  candidate.total_score = total_title_score
  candidate.actual_score = actual_title_score

  db.commit()
  db.refresh(candidate)
  return candidate


@app.post("/admin/champion-of-champion-round/score" , response_model=ChampionOfChampionScoreResponseModel , status_code=200 , dependencies = [Depends(verify_admin)])
def coc_score_submit( payload : ChampionOfChampionScoreInput , db : Session = Depends(getDB)):
    candidate = db.query(ChampionOfChampionScores).filter(ChampionOfChampionScores.chest_number == payload.chest_number).first()
    if not candidate:
        raise HTTPException(status_code=404 , detail=f"Chest Number {payload.chest_number} is not qualified for title round")
    judge_title_score = [ payload.judge_1_score , payload.judge_2_score , payload.judge_3_score , payload.judge_4_score , payload.judge_5_score ]
    total_title_score , actual_title_score = title_round_scoring(judge_title_score)
    candidate.judge_1_total = payload.judge_1_score
    candidate.judge_2_total = payload.judge_2_score
    candidate.judge_3_total = payload.judge_3_score
    candidate.judge_4_total = payload.judge_4_score
    candidate.judge_5_total = payload.judge_5_score
    candidate.total_score = total_title_score
    candidate.actual_score = actual_title_score
    
    db.commit()
    db.refresh(candidate)
    return candidate

@app.get(
    "/release-group-results", response_model=PublicResultResponse, status_code=200
)
def get_results(
    group_name: Literal["A", "B", "C", "D", "E", "F", "G", "SeniorM"],
    gender: Literal["M", "F"],
    db: Session = Depends(getDB),
):
  gender_full = "Male" if gender.strip() == "M" else "Female"

  total_count = (
      db.query(Candidates)
      .filter(Candidates.group_name == group_name, Candidates.gender == gender)
      .count()
  )
  if total_count == 0:
    raise HTTPException(
        status_code=404,
        detail=f"No Candidates found for group {group_name} , {gender_full}",
    )

  if not is_result_released(db, f"group:{group_name}:{gender}"):
    return PublicResultResponse(
        status="Pending",
        group_name=group_name,
        gender=gender,
        unscored_count=0,
        message=(
            f"Results for group {group_name}, {gender_full} have not been"
            " officially released yet."
        ),
        results=[],
    )

  is_not_scored = (
      db.query(Candidates)
      .filter(
          Candidates.group_name == group_name,
          Candidates.gender == gender,
          Candidates.actual_score.is_(None),
      )
      .count()
  )

  if is_not_scored:
    return PublicResultResponse(
        status="Pending",
        group_name=group_name,
        gender=gender,
        unscored_count=is_not_scored,
        message=(
            f"{is_not_scored} Candidates are yet to be scored in group"
            f" {group_name}, {gender_full}"
        ),
        results=[],
    )

  results = (
      db.query(Candidates)
      .filter(Candidates.group_name == group_name, Candidates.gender == gender)
      .order_by(
          Candidates.actual_score.desc(),
          Candidates.tie_breaker_score.desc(),
          Candidates.asana_4_score.desc(),
      )
      .all()
  )

  return PublicResultResponse(
      status="Released",
      group_name=group_name,
      gender=gender,
      unscored_count=0,
      message=f"Results are released for group {group_name}, {gender_full}",
      results=results,
  )


@app.get("/release-title-results", response_model=dict, status_code=200)
def get_title_result(db: Session = Depends(getDB)):
  if not is_result_released(db, "title"):
    return {
        "status": "Pending",
        "yog_kumar": "Pending",
        "yog_kumari": "Pending",
        "yog_sundar": "Pending",
        "yog_sundari": "Pending",
    }

  yog_kumar = (
      db.query(TitleRoundScore)
      .filter(
          TitleRoundScore.gender == "M",
          TitleRoundScore.group_name.in_(["A", "B", "C"]),
          TitleRoundScore.actual_score.isnot(None),
      )
      .order_by(
          TitleRoundScore.won_title.desc().nullslast(),
          TitleRoundScore.actual_score.desc(),
      )
      .first()
  )
  yog_kumari = (
      db.query(TitleRoundScore)
      .filter(
          TitleRoundScore.gender == "F",
          TitleRoundScore.group_name.in_(["A", "B", "C"]),
          TitleRoundScore.actual_score.isnot(None),
      )
      .order_by(
          TitleRoundScore.won_title.desc().nullslast(),
          TitleRoundScore.actual_score.desc(),
      )
      .first()
  )
  yog_sundar = (
      db.query(TitleRoundScore)
      .filter(
          TitleRoundScore.gender == "M",
          TitleRoundScore.group_name == "SeniorM",
          TitleRoundScore.actual_score.isnot(None),
      )
      .order_by(
          TitleRoundScore.won_title.desc().nullslast(),
          TitleRoundScore.actual_score.desc(),
      )
      .first()
  )
  yog_sundari = (
      db.query(TitleRoundScore)
      .filter(
          TitleRoundScore.gender == "F",
          TitleRoundScore.group_name.in_(["D", "E", "F", "G"]),
          TitleRoundScore.actual_score.isnot(None),
      )
      .order_by(
          TitleRoundScore.won_title.desc().nullslast(),
          TitleRoundScore.actual_score.desc(),
      )
      .first()
  )

  return {
      "status": "Released",
      "yog_kumar": (
          PublicTitleResult(
              chest_number=yog_kumar.chest_number,
              name=yog_kumar.name,
              group_name=yog_kumar.group_name,
              gender=yog_kumar.gender,
              actual_score=yog_kumar.actual_score,
              total_score=yog_kumar.total_score,
              title_won="Yoga Kumar",
              institute=yog_kumar.institute,
          )
          if yog_kumar
          else "Pending"
      ),
      "yog_kumari": (
          PublicTitleResult(
              chest_number=yog_kumari.chest_number,
              name=yog_kumari.name,
              group_name=yog_kumari.group_name,
              gender=yog_kumari.gender,
              actual_score=yog_kumari.actual_score,
              total_score=yog_kumari.total_score,
              title_won="Yoga Kumari",
              institute=yog_kumari.institute,
          )
          if yog_kumari
          else "Pending"
      ),
      "yog_sundar": (
          PublicTitleResult(
              chest_number=yog_sundar.chest_number,
              name=yog_sundar.name,
              group_name=yog_sundar.group_name,
              gender=yog_sundar.gender,
              actual_score=yog_sundar.actual_score,
              total_score=yog_sundar.total_score,
              title_won="Yoga Sundar",
              institute=yog_sundar.institute,
          )
          if yog_sundar
          else "Pending"
      ),
      "yog_sundari": (
          PublicTitleResult(
              chest_number=yog_sundari.chest_number,
              name=yog_sundari.name,
              group_name=yog_sundari.group_name,
              gender=yog_sundari.gender,
              actual_score=yog_sundari.actual_score,
              total_score=yog_sundari.total_score,
              title_won="Yoga Sundari",
              institute=yog_sundari.institute,
          )
          if yog_sundari
          else "Pending"
      ),
  }


@app.post("/admin/seed-title-round-candidates" , status_code=200 , dependencies=[Depends(verify_admin)])
def seed_title_round_candidates( db : Session = Depends(getDB)):
    groups_name = ["A" , "B" , "C" , "D" , "E" , "F" , "G" , "SeniorM"]
    genders = ["M" , "F"]
    
    existing_candidates = {
        row[0] for row in db.query(TitleRoundScore.chest_number).all()
    }
    
    added_candidates = []
    
    for group_name in groups_name:
        for gender in genders:
            top_three = db.query(Candidates).filter(Candidates.group_name == group_name , Candidates.gender == gender , Candidates.actual_score.isnot(None)).order_by(Candidates.actual_score.desc() , Candidates.tie_breaker_score.desc()).limit(3).all()
            
            for candidate in top_three:
                if candidate.chest_number in existing_candidates:
                    continue
                
                contender = TitleRoundScore(
                    chest_number = candidate.chest_number,
                    name = candidate.name,
                    group_name = candidate.group_name,
                    gender = candidate.gender,
                    institute = candidate.institute,
                    won_title = False
                )
                
                db.add(contender)
                existing_candidates.add(candidate.chest_number)
                added_candidates.append(candidate.chest_number)
                
    db.commit()
    
    return {
        "message" : "Title round candidates are seeded successfully",
        "added_count" : len(added_candidates),
        "added_candidate_chest_numbers" : added_candidates 
    }
    
    
    
@app.post("/admin/seed-coc-round-candidates" , status_code=200 , dependencies=[Depends(verify_admin)])
def seed_coc_round_candidates( db : Session = Depends(getDB)):
    groups_name = ["A" , "B" , "C" , "D" , "E" , "F" , "G" , "SeniorM"]
    genders = ["M" , "F"]
    
    existing_candidates = {
        row[0] for row in db.query(ChampionOfChampionScores.chest_number).all()
    }
    
    added_candidates = []
    
    for group_name in groups_name:
        for gender in genders:
            top_three = db.query(Candidates).filter(Candidates.group_name == group_name , Candidates.gender == gender , Candidates.actual_score.isnot(None)).order_by(Candidates.actual_score.desc() , Candidates.tie_breaker_score.desc()).limit(1).all()
            
            for candidate in top_three:
                if candidate.chest_number in existing_candidates:
                    continue
                
                contender = ChampionOfChampionScores(
                    chest_number = candidate.chest_number,
                    name = candidate.name,
                    group_name = candidate.group_name,
                    gender = candidate.gender,
                    institute = candidate.institute,
                    won_title = False
                )
                
                db.add(contender)
                existing_candidates.add(candidate.chest_number)
                added_candidates.append(candidate.chest_number)
                
    db.commit()
    
    return {
        "message" : "Champion of Champions round candidates are seeded successfully",
        "added_count" : len(added_candidates),
        "added_candidate_chest_numbers" : added_candidates 
    }
    
    
    
@app.post(
    "/admin/title-round/declare-winner/{chest_number}",
    response_model=TitleScoreResponseModel,
    status_code=200,
    dependencies=[Depends(verify_admin)],
)
def declare_title_winner(chest_number: int, db: Session = Depends(getDB)):
  target = (
      db.query(TitleRoundScore)
      .filter(TitleRoundScore.chest_number == chest_number)
      .first()
  )
  if not target:
    raise HTTPException(
        status_code=404,
        detail=f"Chest number {chest_number} not found in title round",
    )
  if target.actual_score is None:
    raise HTTPException(
        status_code=400,
        detail=(
            "Cannot declare winner for a candidate who has not been scored yet"
        ),
    )

  # Scope reset strictly to the target candidate's title bracket
  if target.gender == "M" and target.group_name in {"A", "B", "C"}:
    bracket_groups = ["A", "B", "C"]
  elif target.gender == "F" and target.group_name in {"A", "B", "C"}:
    bracket_groups = ["A", "B", "C"]
  elif target.gender == "M" and target.group_name == "SeniorM":
    bracket_groups = ["SeniorM"]
  elif target.gender == "F" and target.group_name in {"D", "E", "F", "G"}:
    bracket_groups = ["D", "E", "F", "G"]
  else:
    raise HTTPException(
        status_code=400,
        detail=(
            f"Invalid group/gender bracket ({target.group_name},"
            f" {target.gender}) for title round"
        ),
    )

  db.query(TitleRoundScore).filter(
      TitleRoundScore.gender == target.gender,
      TitleRoundScore.group_name.in_(bracket_groups),
  ).update({"won_title": False}, synchronize_session=False)

  target.won_title = True
  db.commit()
  db.refresh(target)
  return target


@app.post(
    "/admin/coc-round/declare-winner/{chest_number}",
    response_model=ChampionOfChampionScoreResponseModel,
    status_code=200,
    dependencies=[Depends(verify_admin)],
)
def declare_coc_winner(chest_number: int, db: Session = Depends(getDB)):
  target = (
      db.query(ChampionOfChampionScores)
      .filter(ChampionOfChampionScores.chest_number == chest_number)
      .first()
  )
  if not target:
    raise HTTPException(
        status_code=404,
        detail=(
            f"Chest number {chest_number} not found in Champion of Champions"
            " round"
        ),
    )
  if target.actual_score is None:
    raise HTTPException(
        status_code=400,
        detail=(
            "Cannot declare winner for a candidate who has not been scored yet"
        ),
    )

  db.query(ChampionOfChampionScores).update({"won_title": False}, synchronize_session=False)

  target.won_title = True
  db.commit()
  db.refresh(target)
  return target



@app.get(
    "/admin/title-round/candidates",
    response_model=list[TitleScoreResponseModel],
    status_code=200,
    dependencies=[Depends(verify_admin)],
)
def get_title_round_candidates(
    title: Optional[
        Literal["yog_kumar", "yog_kumari", "yog_sundar", "yog_sundari"]
    ] = None,
    db: Session = Depends(getDB),
):
  query = db.query(TitleRoundScore)

  if title == "yog_kumar":
    query = query.filter(
        TitleRoundScore.gender == "M",
        TitleRoundScore.group_name.in_(["A", "B", "C"]),
    )
  elif title == "yog_kumari":
    query = query.filter(
        TitleRoundScore.gender == "F",
        TitleRoundScore.group_name.in_(["A", "B", "C"]),
    )
  elif title == "yog_sundar":
    query = query.filter(
        TitleRoundScore.gender == "M",
        TitleRoundScore.group_name == "SeniorM",
    )
  elif title == "yog_sundari":
    query = query.filter(
        TitleRoundScore.gender == "F",
        TitleRoundScore.group_name.in_(["D", "E", "F", "G"]),
    )

  return query.order_by(
      TitleRoundScore.won_title.desc().nullslast(),
      TitleRoundScore.actual_score.desc().nullslast(),
      TitleRoundScore.chest_number.asc(),
  ).all()


@app.get(
    "/admin/coc-round/candidates",
    response_model=list[ChampionOfChampionScoreResponseModel],
    status_code=200,
    dependencies=[Depends(verify_admin)],
)
def get_coc_round_candidates(
    db: Session = Depends(getDB),
):
  query = db.query(ChampionOfChampionScores)

  return query.order_by(
      ChampionOfChampionScores.won_title.desc().nullslast(),
      ChampionOfChampionScores.actual_score.desc().nullslast(),
      ChampionOfChampionScores.chest_number.asc(),
  ).all()
  
  
@app.get("/release-coc-results", response_model=dict, status_code=200)
def get_coc_results(db: Session = Depends(getDB)):
  if not is_result_released(db, "coc"):
    return {
        "status": "Pending",
        "champion_of_champions": "Pending",
    }

  total_contenders = db.query(ChampionOfChampionScores).count()
  unscored_count = (
      db.query(ChampionOfChampionScores)
      .filter(ChampionOfChampionScores.actual_score.is_(None))
      .count()
  )

  if total_contenders == 0 or unscored_count > 0:
    return {
        "status": "Pending",
        "champion_of_champions": "Pending",
        "unscored_count": unscored_count,
    }

  winner = (
      db.query(ChampionOfChampionScores)
      .filter(ChampionOfChampionScores.actual_score.isnot(None))
      .order_by(
          ChampionOfChampionScores.won_title.desc().nullslast(),
          ChampionOfChampionScores.actual_score.desc(),
          ChampionOfChampionScores.total_score.desc(),
          ChampionOfChampionScores.chest_number.asc(),
      )
      .first()
  )

  return {
      "status": "Released",
      "champion_of_champions": PublicTitleResult(
          chest_number=winner.chest_number,
          name=winner.name,
          group_name=winner.group_name,
          gender=winner.gender,
          actual_score=winner.actual_score,
          total_score=winner.total_score,
          title_won="Champion of Champions",
          institute=winner.institute,
      ),
  }
  
  
  
@app.post(
    "/admin/title-round/add/{chest_number}",
    response_model=TitleScoreResponseModel,
    status_code=200,
    dependencies=[Depends(verify_admin)],
)
def add_title_round_candidate(chest_number: int, db: Session = Depends(getDB)):
  candidate = (
      db.query(Candidates)
      .filter(Candidates.chest_number == chest_number)
      .first()
  )
  if not candidate:
    raise HTTPException(
        status_code=404,
        detail=f"Candidate with chest number {chest_number} not found",
    )

  exists = (
      db.query(TitleRoundScore)
      .filter(TitleRoundScore.chest_number == chest_number)
      .first()
  )
  if exists:
    raise HTTPException(
        status_code=400,
        detail=(
            f"Chest number {chest_number} is already in the title round"
        ),
    )

  contender = TitleRoundScore(
      chest_number=candidate.chest_number,
      name=candidate.name,
      group_name=candidate.group_name,
      gender=candidate.gender,
      institute=candidate.institute,
      won_title=False,
  )
  db.add(contender)
  db.commit()
  db.refresh(contender)
  return contender


@app.post(
    "/admin/coc-round/add/{chest_number}",
    response_model=ChampionOfChampionScoreResponseModel,
    status_code=200,
    dependencies=[Depends(verify_admin)],
)
def add_coc_round_candidate(chest_number: int, db: Session = Depends(getDB)):
  candidate = (
      db.query(Candidates)
      .filter(Candidates.chest_number == chest_number)
      .first()
  )
  if not candidate:
    raise HTTPException(
        status_code=404,
        detail=f"Candidate with chest number {chest_number} not found",
    )

  exists = (
      db.query(ChampionOfChampionScores)
      .filter(ChampionOfChampionScores.chest_number == chest_number)
      .first()
  )
  if exists:
    raise HTTPException(
        status_code=400,
        detail=(
            f"Chest number {chest_number} is already in the Champion of"
            " Champions round"
        ),
    )

  contender = ChampionOfChampionScores(
      chest_number=candidate.chest_number,
      name=candidate.name,
      group_name=candidate.group_name,
      gender=candidate.gender,
      institute=candidate.institute,
      won_title=False,
  )
  db.add(contender)
  db.commit()
  db.refresh(contender)
  return contender


@app.delete(
    "/admin/title-round/remove/{chest_number}",
    status_code=200,
    dependencies=[Depends(verify_admin)],
)
def remove_title_round_candidate(
    chest_number: int, db: Session = Depends(getDB)
):
  contender = (
      db.query(TitleRoundScore)
      .filter(TitleRoundScore.chest_number == chest_number)
      .first()
  )
  if not contender:
    raise HTTPException(
        status_code=404,
        detail=f"Chest number {chest_number} not found in title round",
    )

  db.delete(contender)
  db.commit()
  return {
      "message": "Removed candidate from title round",
      "chest_number": chest_number,
  }


@app.delete(
    "/admin/coc-round/remove/{chest_number}",
    status_code=200,
    dependencies=[Depends(verify_admin)],
)
def remove_coc_round_candidate(chest_number: int, db: Session = Depends(getDB)):
  contender = (
      db.query(ChampionOfChampionScores)
      .filter(ChampionOfChampionScores.chest_number == chest_number)
      .first()
  )
  if not contender:
    raise HTTPException(
        status_code=404,
        detail=(
            f"Chest number {chest_number} not found in Champion of Champions"
            " round"
        ),
    )

  db.delete(contender)
  db.commit()
  return {
      "message": "Removed candidate from Champion of Champions round",
      "chest_number": chest_number,
  }
  
  
class CandidateUpdate(BaseModel):
  name: Optional[str] = Field(default=None, min_length=1)
  group_name: Optional[
      Literal["A", "B", "C", "D", "E", "F", "G", "SeniorM"]
  ] = None
  gender: Optional[Literal["M", "F"]] = None
  institute: Optional[str] = Field(default=None, min_length=1)


@app.patch(
    "/admin/candidates/{chest_number}",
    response_model=CandidateResponse,
    status_code=200,
    dependencies=[Depends(verify_admin)],
)
def update_candidate(
    chest_number: int, payload: CandidateUpdate, db: Session = Depends(getDB)
):
  candidate = (
      db.query(Candidates)
      .filter(Candidates.chest_number == chest_number)
      .first()
  )
  if not candidate:
    raise HTTPException(
        status_code=404,
        detail=f"Candidate with chest number {chest_number} not found",
    )

  if payload.name is not None:
    candidate.name = payload.name.strip()
  if payload.group_name is not None:
    candidate.group_name = payload.group_name.strip()
  if payload.gender is not None:
    candidate.gender = payload.gender.strip()
  if payload.institute is not None:
    candidate.institute = payload.institute.strip()

  # Keep seeded round rows in sync if name/group/gender/institute changed
  title_row = (
      db.query(TitleRoundScore)
      .filter(TitleRoundScore.chest_number == chest_number)
      .first()
  )
  if title_row:
    title_row.name = candidate.name
    title_row.group_name = candidate.group_name
    title_row.gender = candidate.gender
    title_row.institute = candidate.institute

  coc_row = (
      db.query(ChampionOfChampionScores)
      .filter(ChampionOfChampionScores.chest_number == chest_number)
      .first()
  )
  if coc_row:
    coc_row.name = candidate.name
    coc_row.group_name = candidate.group_name
    coc_row.gender = candidate.gender
    coc_row.institute = candidate.institute

  db.commit()
  db.refresh(candidate)
  return candidate


@app.delete(
    "/admin/candidates/{chest_number}",
    status_code=200,
    dependencies=[Depends(verify_admin)],
)
def delete_candidate(chest_number: int, db: Session = Depends(getDB)):
  candidate = (
      db.query(Candidates)
      .filter(Candidates.chest_number == chest_number)
      .first()
  )
  if not candidate:
    raise HTTPException(
        status_code=404,
        detail=f"Candidate with chest number {chest_number} not found",
    )

  db.query(TitleRoundScore).filter(
      TitleRoundScore.chest_number == chest_number
  ).delete(synchronize_session=False)
  db.query(ChampionOfChampionScores).filter(
      ChampionOfChampionScores.chest_number == chest_number
  ).delete(synchronize_session=False)
  db.delete(candidate)
  db.commit()

  return {
      "message": "Candidate and any seeded round entries deleted",
      "chest_number": chest_number,
  }
  
  
@app.get(
    "/admin/export-results",
    status_code=200,
    dependencies=[Depends(verify_admin)],
)
def export_results(
    round_type: Literal["group", "title", "coc"] = "group",
    export_format: Literal["json", "csv"] = "json",
    db: Session = Depends(getDB),
):
  rows_data = []

  if round_type == "group":
    candidates = (
        db.query(Candidates)
        .order_by(
            Candidates.group_name.asc(),
            Candidates.gender.asc(),
            Candidates.actual_score.desc().nullslast(),
            Candidates.tie_breaker_score.desc().nullslast(),
            Candidates.chest_number.asc(),
        )
        .all()
    )
    for c in candidates:
      rows_data.append({
          "round": "group",
          "chest_number": c.chest_number,
          "name": c.name,
          "group_name": c.group_name,
          "gender": c.gender,
          "institute": c.institute,
          "asana_4_score": c.asana_4_score,
          "total_score": c.total_score,
          "actual_score": c.actual_score,
          "tie_breaker_score": c.tie_breaker_score,
      })

  elif round_type == "title":
    contenders = (
        db.query(TitleRoundScore)
        .order_by(
            TitleRoundScore.group_name.asc(),
            TitleRoundScore.gender.asc(),
            TitleRoundScore.won_title.desc().nullslast(),
            TitleRoundScore.actual_score.desc().nullslast(),
            TitleRoundScore.chest_number.asc(),
        )
        .all()
    )
    for t in contenders:
      rows_data.append({
          "round": "title",
          "chest_number": t.chest_number,
          "name": t.name,
          "group_name": t.group_name,
          "gender": t.gender,
          "institute": t.institute,
          "total_score": t.total_score,
          "actual_score": t.actual_score,
          "won_title": bool(t.won_title),
      })

  else:  # "coc"
    contenders = (
        db.query(ChampionOfChampionScores)
        .order_by(
            ChampionOfChampionScores.won_title.desc().nullslast(),
            ChampionOfChampionScores.actual_score.desc().nullslast(),
            ChampionOfChampionScores.chest_number.asc(),
        )
        .all()
    )
    for coc in contenders:
      rows_data.append({
          "round": "coc",
          "chest_number": coc.chest_number,
          "name": coc.name,
          "group_name": coc.group_name,
          "gender": coc.gender,
          "institute": coc.institute,
          "total_score": coc.total_score,
          "actual_score": coc.actual_score,
          "won_title": bool(coc.won_title),
      })

  if export_format == "json":
    return {
        "round_type": round_type,
        "count": len(rows_data),
        "results": rows_data,
    }

  output = io.StringIO()
  if rows_data:
    writer = csv.DictWriter(output, fieldnames=list(rows_data[0].keys()))
    writer.writeheader()
    writer.writerows(rows_data)
  else:
    output.write("round,chest_number,name,group_name,gender,institute\n")

  output.seek(0)
  return StreamingResponse(
      iter([output.getvalue()]),
      media_type="text/csv",
      headers={
          "Content-Disposition": (
              f'attachment; filename="{round_type}_results.csv"'
          )
      },
  )
  
  
@app.get("/analytics/overview", status_code=200)
def get_competition_overview(db: Session = Depends(getDB)):
  all_candidates = db.query(Candidates).all()
  title_contenders = db.query(TitleRoundScore).all()
  coc_contenders = db.query(ChampionOfChampionScores).all()

  total_candidates = len(all_candidates)
  scored_candidates = 0
  male_count = 0
  female_count = 0
  institutes_set = set()

  for c in all_candidates:
    if c.actual_score is not None:
      scored_candidates += 1
    if c.gender == "M":
      male_count += 1
    elif c.gender == "F":
      female_count += 1
    if c.institute and c.institute.strip():
      institutes_set.add(c.institute.strip())

  return {
      "total_candidates": total_candidates,
      "scored_candidates": scored_candidates,
      "unscored_candidates": total_candidates - scored_candidates,
      "male_candidates": male_count,
      "female_candidates": female_count,
      "total_institutes": len(institutes_set),
      "title_round_contenders": len(title_contenders),
      "coc_round_contenders": len(coc_contenders),
  }


@app.get("/analytics/institutes", status_code=200)
def get_institute_analytics(db: Session = Depends(getDB)):
  all_candidates = db.query(Candidates).all()
  total_candidates = len(all_candidates)

  if total_candidates == 0:
    return {
        "total_candidates": 0,
        "total_institutes": 0,
        "institutes": [],
    }

  grouped_by_institute = {}
  for c in all_candidates:
    if not c.institute or not c.institute.strip():
      continue
    inst_name = c.institute.strip()
    if inst_name not in grouped_by_institute:
      grouped_by_institute[inst_name] = []
    grouped_by_institute[inst_name].append(c)

  institutes = []
  for inst_name, members in grouped_by_institute.items():
    candidate_count = len(members)
    percentage_share = round((candidate_count / total_candidates) * 100, 2)

    actual_scores = [
        float(m.actual_score) for m in members if m.actual_score is not None
    ]
    scored_count = len(actual_scores)

    if scored_count > 0:
      avg_actual_score = round(sum(actual_scores) / scored_count, 2)
      highest_actual_score = max(actual_scores)
    else:
      avg_actual_score = None
      highest_actual_score = None

    institutes.append({
        "institute": inst_name,
        "candidate_count": candidate_count,
        "percentage_share": percentage_share,
        "scored_count": scored_count,
        "avg_actual_score": avg_actual_score,
        "highest_actual_score": highest_actual_score,
    })

  institutes.sort(
      key=lambda item: (-item["candidate_count"], item["institute"])
  )

  return {
      "total_candidates": total_candidates,
      "total_institutes": len(institutes),
      "institutes": institutes,
  }


@app.get("/analytics/groups", status_code=200)
def get_group_marks_analytics(db: Session = Depends(getDB)):
  all_candidates = db.query(Candidates).all()

  grouped_brackets = {}
  for c in all_candidates:
    key = (c.group_name, c.gender)
    if key not in grouped_brackets:
      grouped_brackets[key] = []
    grouped_brackets[key].append(c)

  groups = []
  for (group_name, gender), members in grouped_brackets.items():
    total_candidates = len(members)
    actual_scores = [
        float(m.actual_score) for m in members if m.actual_score is not None
    ]
    total_scores = [
        float(m.total_score) for m in members if m.total_score is not None
    ]

    scored_candidates = len(actual_scores)
    unscored = total_candidates - scored_candidates

    if scored_candidates > 0:
      avg_actual_score = round(sum(actual_scores) / scored_candidates, 2)
      max_actual_score = max(actual_scores)
      min_actual_score = min(actual_scores)
    else:
      avg_actual_score = None
      max_actual_score = None
      min_actual_score = None

    if len(total_scores) > 0:
      avg_total_score = round(sum(total_scores) / len(total_scores), 2)
    else:
      avg_total_score = None

    groups.append({
        "group_name": group_name,
        "gender": gender,
        "total_candidates": total_candidates,
        "scored_candidates": scored_candidates,
        "unscored_candidates": unscored,
        "is_complete": total_candidates > 0 and unscored == 0,
        "avg_actual_score": avg_actual_score,
        "max_actual_score": max_actual_score,
        "min_actual_score": min_actual_score,
        "avg_total_score": avg_total_score,
    })

  groups.sort(key=lambda item: (item["group_name"], item["gender"]))

  return {"groups": groups}



@app.post(
    "/admin/judges",
    response_model=JudgeResponse,
    status_code=201,
    dependencies=[Depends(verify_admin)],
)
def create_judge(payload: JudgeCreate, db: Session = Depends(getDB)):
  judge = Judges(
      judge_name=payload.judge_name.strip(),
      group_judge_id_match={},
  )
  db.add(judge)
  db.commit()
  db.refresh(judge)
  return judge


@app.get(
    "/admin/judges",
    response_model=list[JudgeResponse],
    status_code=200,
    dependencies=[Depends(verify_admin)],
)
def list_judges(db: Session = Depends(getDB)):
  return db.query(Judges).order_by(Judges.id.asc()).all()


@app.post(
    "/admin/judges/live-group",
    response_model=JudgeResponse,
    status_code=200,
    dependencies=[Depends(verify_admin)],
)
def update_live_judging_group(
    payload: LiveGroupJudgeUpdate, db: Session = Depends(getDB)
):
  judge = db.query(Judges).filter(Judges.id == payload.judge_id).first()
  if not judge:
    raise HTTPException(
        status_code=404, detail=f"Judge with id {payload.judge_id} not found"
    )

  current_map = dict(judge.group_judge_id_match or {})
  bracket_key = (
      f"{payload.group_name}_{payload.gender}"
      if payload.gender
      else payload.group_name
  )

  if payload.status == "cleared":
    current_map.pop(bracket_key, None)
    # Also clean up legacy key if gender was passed
    if payload.gender and payload.group_name in current_map:
      current_map.pop(payload.group_name, None)
  else:
    current_map[bracket_key] = {
        "group_name": payload.group_name,
        "gender": payload.gender,
        "judge_slot": payload.judge_slot,
        "updated_at": datetime.now(timezone.utc).isoformat(),
    }

  judge.group_judge_id_match = current_map
  flag_modified(judge, "group_judge_id_match")
  db.commit()
  db.refresh(judge)
  return judge


@app.get("/judges/live-assignments", status_code=200)
def get_live_judge_assignments(db: Session = Depends(getDB)):
  judges = db.query(Judges).order_by(Judges.id.asc()).all()
  active_by_bracket = {}

  for j in judges:
    mapping = j.group_judge_id_match or {}
    for bracket_key, info in mapping.items():
      if isinstance(info, dict):
        active_by_bracket.setdefault(bracket_key, []).append({
            "judge_id": j.id,
            "judge_name": j.judge_name,
            "group_name": info.get("group_name"),
            "gender": info.get("gender"),
            "judge_slot": info.get("judge_slot"),
            "updated_at": info.get("updated_at"),
        })

  return {
      "judges": judges,
      "active_by_bracket": active_by_bracket,
  }
  
@app.get("/title-round/scores", status_code=200)
def get_public_title_round_scores(db: Session = Depends(getDB)):
  if not is_result_released(db, "title"):
    return {
        "status": "Pending",
        "message": "Title Round scores have not been officially released yet.",
        "scores": [],
    }
  rows = (
      db.query(TitleRoundScore)
      .order_by(
          TitleRoundScore.won_title.desc().nullslast(),
          TitleRoundScore.actual_score.desc().nullslast(),
          TitleRoundScore.chest_number.asc(),
      )
      .all()
  )
  return {
      "status": "Released",
      "scores": [
          TitleScoreResponseModel.model_validate(r) for r in rows
      ],
  }


@app.get("/coc-round/scores", status_code=200)
def get_public_coc_round_scores(db: Session = Depends(getDB)):
  if not is_result_released(db, "coc"):
    return {
        "status": "Pending",
        "message": (
            "Champion of Champions scores have not been officially released"
            " yet."
        ),
        "scores": [],
    }
  rows = (
      db.query(ChampionOfChampionScores)
      .order_by(
          ChampionOfChampionScores.won_title.desc().nullslast(),
          ChampionOfChampionScores.actual_score.desc().nullslast(),
          ChampionOfChampionScores.chest_number.asc(),
      )
      .all()
  )
  return {
      "status": "Released",
      "scores": [
          ChampionOfChampionScoreResponseModel.model_validate(r) for r in rows
      ],
  }
        
        
    
         
        
        
        
    
    
    


    
    




    


        