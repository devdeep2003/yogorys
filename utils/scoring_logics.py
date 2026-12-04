from fastapi import HTTPException
import math


def group_scoring(judge_scores: list[float] , asana_4_score : float) -> tuple[float, float , float]:
  if len(judge_scores) != 4:
    raise HTTPException( status_code=400 , 
        detail = "Incomplete Scores are not accepted , Need all the 4 judges scores"
    )
  for score in judge_scores:
    if score is None or not math.isfinite(score) or score < 0 or score > 40:
      raise HTTPException(
        status_code=400, detail="Invalid score: must be between 0 and 40"
    )
  scores = list(judge_scores)
  total_score = sum(scores)
  tie_score = total_score - asana_4_score
  max_score = max(scores)
  min_score = min(scores)
  scores.remove(max_score)
  scores.remove(min_score)
  actual_score = sum(scores)
  return round(total_score,2), round(actual_score,2) , round(tie_score/3.0 , 3)


def title_round_scoring(
    judge_title_round_scores: list[float],
) -> tuple[float, float]:
  if len(judge_title_round_scores) != 5:
    raise HTTPException( status_code=400 , 
            detail = "Incomplete Scores are not accepted , Need all the 5 judges scores"
        )
  for score in judge_title_round_scores:
    if score is None or not math.isfinite(score) or score < 0 or score > 40:
      raise HTTPException(
        status_code=400, detail="Invalid score: must be between 0 and 40"
    ) 
  scores = list(judge_title_round_scores)
  total_score = sum(scores)
  max_score = max(scores)
  min_score = min(scores)
  scores.remove(max_score)
  scores.remove(min_score)
  actual_score = sum(scores)
  return round(total_score,2), round(actual_score,2)

