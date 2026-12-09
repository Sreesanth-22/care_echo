from sqlalchemy import Column, Index, Integer, Text
from database import Base


class FormularyDrug(Base):
    """Hospital-wide drug formulary — used for vocabulary matching in addition
    to (not instead of) each doctor's own frequently-prescribed list."""

    __tablename__ = "formulary_drugs"

    id = Column(Integer, primary_key=True, autoincrement=True)
    drug_name = Column(Text, nullable=False)
    chemical_name = Column(Text)

    __table_args__ = (
        Index("uq_formulary_drug_name", "drug_name", unique=True),
    )
