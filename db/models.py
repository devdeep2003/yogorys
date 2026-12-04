from sqlalchemy import Column , Integer , String , CheckConstraint , Float  , Boolean , DateTime
from sqlalchemy.dialects.postgresql import JSONB
from db.database import Base

class ResultRelease(Base):
  __tablename__ = "result_releases"

  release_key = Column(String, primary_key=True, index=True)
  is_released = Column(Boolean, nullable=False, default=False)
  released_at = Column(DateTime(timezone=True), nullable=True)

class Candidates( Base ):
    __tablename__ = "candidates"
    __table_args__ = ( CheckConstraint("gender IN ('M' , 'F' )" , name="ck_candidate_gender_mf"), )
    
    id = Column( Integer , primary_key=True , index=True)
    chest_number = Column ( Integer , unique=True , nullable=False , index=True)
    name = Column ( String , nullable=False )
    group_name = Column ( String , nullable=False )
    gender = Column( String , nullable=False)
    institute = Column( String , nullable=False )
    judge_1_total = Column ( Float , nullable=True )
    judge_2_total = Column ( Float , nullable=True )
    judge_3_total = Column ( Float , nullable=True )
    judge_4_total = Column ( Float , nullable=True )
    asana_4_score = Column ( Float , nullable=True )
    total_score = Column ( Float , nullable=True )
    actual_score = Column( Float , nullable=True )
    tie_breaker_score = Column ( Float , nullable=True )
    
class Judges( Base ):
    __tablename__ = "judges"
    
    id = Column( Integer , primary_key=True , index=True)
    judge_name = Column ( String , nullable=False )
    group_judge_id_match = Column( JSONB , nullable=True , default=dict )
    
class TitleRoundScore ( Base ):
    __tablename__ = "title_round_score"
    
    id = Column( Integer , primary_key=True , index=True )
    chest_number = Column ( Integer , nullable=False  , unique=True)
    name = Column ( String , nullable=False )
    group_name = Column ( String , nullable=False )
    gender = Column ( String , nullable=False )
    institute = Column ( String , nullable=False )
    judge_1_total = Column ( Float , nullable=True )
    judge_2_total = Column ( Float , nullable=True )
    judge_3_total = Column ( Float , nullable=True )
    judge_4_total = Column ( Float , nullable=True )
    judge_5_total = Column ( Float , nullable=True )
    total_score = Column ( Float , nullable=True )
    actual_score = Column( Float , nullable=True )
    won_title = Column ( Boolean , nullable=True , default=False)
    
class ChampionOfChampionScores ( Base ) :
    __tablename__ = "champion_of_champion_score"
    
    id = Column( Integer , primary_key=True , index=True )
    chest_number = Column ( Integer , nullable=False  , unique=True)
    name = Column ( String , nullable=False )
    group_name = Column ( String , nullable=False )
    gender = Column ( String , nullable=False )
    institute = Column ( String , nullable=False )
    judge_1_total = Column ( Float , nullable=True )
    judge_2_total = Column ( Float , nullable=True )
    judge_3_total = Column ( Float , nullable=True )
    judge_4_total = Column ( Float , nullable=True )
    judge_5_total = Column ( Float , nullable=True )
    total_score = Column ( Float , nullable=True )
    actual_score = Column( Float , nullable=True )
    won_title = Column ( Boolean , nullable=True , default=False)
    