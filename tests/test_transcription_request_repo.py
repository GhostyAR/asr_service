def test_transcription_request_model_creation():
    from app.db.models.transcription_request import TranscriptionRequest
    import uuid

    # Test basic instantiation
    request = TranscriptionRequest(
        id=uuid.uuid4(),
        user_id=uuid.uuid4(),
        audio_file_id=uuid.uuid4(),
        status="pending"
    )

    assert request.user_id is not None
    assert request.audio_file_id is not None
    assert request.status == "pending"
    assert request.created_at is not None


def test_transcription_request_schemas():
    from app.schemas.transcription_request import TranscriptionRequestCreate, TranscriptionRequestRead
    import uuid
    from datetime import datetime

    # Test Create schema
    create_data = TranscriptionRequestCreate(audio_file_id=uuid.uuid4())
    assert create_data.audio_file_id is not None

    # Test Read schema
    read_data = TranscriptionRequestRead(
        id=uuid.uuid4(),
        user_id=uuid.uuid4(),
        audio_file_id=uuid.uuid4(),
        status="pending",
        created_at=datetime.now(),
        updated_at=datetime.now()
    )
    assert read_data.id is not None
    assert read_data.status == "pending"