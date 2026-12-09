from sqlalchemy import Column, Index, Integer, String, Text
from database import Base


class Drug(Base):
    __tablename__ = "drugs"

    id = Column(Integer, primary_key=True, autoincrement=True)
    doctor_name = Column(String(200), nullable=False, index=True)
    drug_name = Column(String(200), nullable=False)
    chemical_name = Column(Text)

    __table_args__ = (
        Index("uq_doctor_drug_name", "doctor_name", "drug_name", unique=True),
    )
