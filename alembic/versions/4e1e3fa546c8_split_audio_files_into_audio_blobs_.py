"""split audio_files into audio_blobs + audio_files for content dedup

Revision ID: 4e1e3fa546c8
Revises: dfc103ea2ed0
Create Date: 2026-08-11 02:05:42.384955+00:00

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '4e1e3fa546c8'
down_revision: Union[str, Sequence[str], None] = 'dfc103ea2ed0'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Create audio_blobs, migrate data, restructure audio_files and transcription_requests."""
    # 1. Create audio_blobs table
    op.create_table('audio_blobs',
        sa.Column('sha256_checksum', sa.String(), nullable=False),
        sa.Column('stored_filename', sa.String(), nullable=False),
        sa.Column('file_path', sa.String(), nullable=False),
        sa.Column('file_size', sa.Integer(), nullable=False),
        sa.Column('mime_type', sa.String(), nullable=False),
        sa.PrimaryKeyConstraint('sha256_checksum')
    )

    # 2. Migrate existing audio_files data into audio_blobs (dedup by checksum)
    # This inserts distinct rows — ON CONFLICT handles duplicates
    op.execute("""
        INSERT INTO audio_blobs (sha256_checksum, stored_filename, file_path, file_size, mime_type)
        SELECT DISTINCT sha256_checksum, stored_filename, file_path, file_size, mime_type
        FROM audio_files
        WHERE sha256_checksum IS NOT NULL
        ON CONFLICT (sha256_checksum) DO NOTHING
    """)

    # 3. Add blob_checksum column to audio_files (nullable temporarily)
    op.add_column('audio_files',
        sa.Column('blob_checksum', sa.String(), nullable=True)
    )
    op.create_foreign_key(
        'audio_files_blob_checksum_fkey',
        'audio_files', 'audio_blobs',
        ['blob_checksum'], ['sha256_checksum']
    )

    # 4. Populate blob_checksum from existing sha256_checksum
    op.execute("""
        UPDATE audio_files af
        SET blob_checksum = af.sha256_checksum
        WHERE af.sha256_checksum IS NOT NULL
    """)

    # 5. Make blob_checksum NOT NULL now that all rows are populated
    # NOTE: if there are existing NULL checksums, this will fail —
    # ensure data migration above handles all cases.
    op.alter_column('audio_files', 'blob_checksum', nullable=False)

    # 6. Remove unique constraint on sha256_checksum (no longer unique per-row)
    op.drop_constraint('audio_files_sha256_checksum_key', 'audio_files', type_='unique')

    # 7. Drop blob-level columns from audio_files (now in audio_blobs)
    op.drop_column('audio_files', 'stored_filename')
    op.drop_column('audio_files', 'file_path')
    op.drop_column('audio_files', 'mime_type')
    op.drop_column('audio_files', 'file_size')
    op.drop_column('audio_files', 'sha256_checksum')

    # 8. Clean up transcription_requests — remove denormalized blob-level columns
    #    and the unique constraint on sha256_checksum.
    #    stored_filename is now sourced via audio_file.blob.stored_filename at runtime.
    op.drop_constraint('transcription_requests_sha256_checksum_key', 'transcription_requests', type_='unique')
    op.drop_column('transcription_requests', 'stored_filename')
    op.drop_column('transcription_requests', 'file_path')
    op.drop_column('transcription_requests', 'mime_type')
    op.drop_column('transcription_requests', 'file_size')
    op.drop_column('transcription_requests', 'sha256_checksum')


def downgrade() -> None:
    """Reverse the restructuring."""
    # 1. Restore transcription_requests blob-level columns
    op.add_column('transcription_requests',
        sa.Column('sha256_checksum', sa.String(), nullable=False)
    )
    op.create_unique_constraint('transcription_requests_sha256_checksum_key',
        'transcription_requests', ['sha256_checksum'])
    op.add_column('transcription_requests',
        sa.Column('stored_filename', sa.String(), nullable=False)
    )
    op.add_column('transcription_requests',
        sa.Column('file_path', sa.String(), nullable=False)
    )
    op.add_column('transcription_requests',
        sa.Column('mime_type', sa.String(), nullable=False)
    )
    op.add_column('transcription_requests',
        sa.Column('file_size', sa.Integer(), nullable=False)
    )

    # 2. Populate transcription_requests blob-level columns from audio_blobs via audio_files
    op.execute("""
        UPDATE transcription_requests tr
        SET stored_filename = ab.stored_filename,
            file_path = ab.file_path,
            mime_type = ab.mime_type,
            file_size = ab.file_size,
            sha256_checksum = ab.sha256_checksum
        FROM audio_blobs ab
        WHERE tr.audio_file_id IN (
            SELECT af.id FROM audio_files af WHERE af.blob_checksum = ab.sha256_checksum
        )
    """)

    # 3. Add back blob-level columns to audio_files
    op.add_column('audio_files',
        sa.Column('sha256_checksum', sa.String(), nullable=False)
    )
    op.create_unique_constraint('audio_files_sha256_checksum_key',
        'audio_files', ['sha256_checksum'])
    op.add_column('audio_files',
        sa.Column('stored_filename', sa.String(), nullable=False)
    )
    op.add_column('audio_files',
        sa.Column('file_path', sa.String(), nullable=False)
    )
    op.add_column('audio_files',
        sa.Column('mime_type', sa.String(), nullable=False)
    )
    op.add_column('audio_files',
        sa.Column('file_size', sa.Integer(), nullable=False)
    )

    # 4. Populate from audio_blobs via blob_checksum
    op.execute("""
        UPDATE audio_files af
        SET stored_filename = ab.stored_filename,
            file_path = ab.file_path,
            mime_type = ab.mime_type,
            file_size = ab.file_size,
            sha256_checksum = ab.sha256_checksum
        FROM audio_blobs ab
        WHERE af.blob_checksum = ab.sha256_checksum
    """)

    # 5. Drop blob_checksum FK and column
    op.drop_constraint('audio_files_blob_checksum_fkey', 'audio_files', type_='foreignkey')
    op.drop_column('audio_files', 'blob_checksum')

    # 6. Drop audio_blobs table
    op.drop_table('audio_blobs')
