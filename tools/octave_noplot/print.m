function varargout = print (varargin)
  % stand-in for reference runs of octave-to-fortran: draws nothing, but leaves
  % an empty file of the requested name (as later commands may expect one)
  for k = 1:nargin
    a = varargin{k};
    if (ischar (a) && ! isempty (a) && a(1) != '-')
      fid = fopen (a, 'w');
      if (fid >= 0)
        fclose (fid);
      end
    end
  end
  varargout = cell (1, nargout);
end
