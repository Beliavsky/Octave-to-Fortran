function varargout = saveas (varargin)
  % stand-in for reference runs of octave-to-fortran: draws nothing, but leaves
  % an empty file of the requested name
  if (nargin >= 2 && ischar (varargin{2}))
    fid = fopen (varargin{2}, 'w');
    if (fid >= 0)
      fclose (fid);
    end
  end
  varargout = cell (1, nargout);
end
