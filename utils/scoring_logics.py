from fastapi import HTTPException


def group_scoring(judge_scores: list[float] , asana_4_score : float) -> tuple[float, float , float]:
  if len(judge_scores) != 4:
    raise HTTPException( status_code=400 , 
        detail = "Incomplete Scores are not accepted , Need all the 4 judges scores"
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
  scores = list(judge_title_round_scores)
  total_score = sum(scores)
  max_score = max(scores)
  min_score = min(scores)
  scores.remove(max_score)
  scores.remove(min_score)
  actual_score = sum(scores)
  return round(total_score,2), round(actual_score,2)

